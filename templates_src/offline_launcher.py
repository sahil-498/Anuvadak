"""Start the generated application on this computer (source or frozen mode)."""
from __future__ import annotations

import argparse
import getpass
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import webbrowser


ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)).resolve()


def _write_json(path, value):
    temporary = path.with_name(path.name + ".tmp-" + secrets.token_hex(8))
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(value, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _identity():
    data = json.loads((ROOT / "appforge-offline.json").read_text(encoding="utf-8"))
    if data.get("format") != 1 or str(uuid.UUID(data["application_id"])) != data["application_id"]:
        raise ValueError("Invalid project identity metadata.")
    return data


def _data_dir(identity):
    local = os.environ.get("LOCALAPPDATA")
    if not local or not Path(local).is_absolute() or not Path(local).is_dir():
        raise RuntimeError("LOCALAPPDATA must name an available absolute directory.")
    path = Path(local) / "AppForgeApps" / identity["application_id"]
    path.mkdir(parents=True, exist_ok=True)
    metadata = path / "installation.json"
    if metadata.exists():
        state = json.loads(metadata.read_text(encoding="utf-8"))
        if (state.get("format") != 1 or state.get("application_id") != identity["application_id"]
                or type(state.get("admin_initialized")) is not bool):
            raise RuntimeError("Installation metadata is incompatible; preserve the data and contact support.")
        if state["admin_initialized"] and (not (path / "app.sqlite3").is_file() or not (path / "secret.key").is_file()):
            raise RuntimeError("Installation database or secret is missing; startup stopped.")
    else:
        if (path / "app.sqlite3").exists() or (path / "secret.key").exists():
            raise RuntimeError("Installation metadata is missing for existing data; startup stopped.")
        state = {"format": 1, "application_id": identity["application_id"], "admin_initialized": False}
        _write_json(metadata, state)
    (path / "media").mkdir(exist_ok=True)
    return path, state


def _secret(path):
    secret_path = path / "secret.key"
    if not secret_path.exists():
        if (path / "app.sqlite3").exists():
            raise RuntimeError("Secret is missing for an existing database; startup stopped.")
        try:
            with secret_path.open("x", encoding="ascii") as stream:
                stream.write(secrets.token_urlsafe(64))
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError:
            pass
    value = secret_path.read_text(encoding="ascii")
    if len(value) < 64:
        raise RuntimeError("Persistent secret is invalid; startup stopped.")
    return value


class InstanceLock:
    def __init__(self, path):
        self.stream = (path / "instance.lock").open("a+b")
        self.stream.seek(0, 2)
        if self.stream.tell() == 0:
            self.stream.write(b"0")
            self.stream.flush()

    def acquire(self):
        self.stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def close(self):
        self.stream.close()


def _existing_url(path):
    try:
        instance = json.loads((path / "instance.json").read_text(encoding="utf-8"))
        port, token = instance["port"], instance["token"]
        if not isinstance(port, int) or not 1 <= port <= 65535 or not isinstance(token, str) or len(token) != 64:
            return None
        url = f"http://127.0.0.1:{port}/"
        request = urllib.request.Request(url + "__appforge_instance__", headers={"X-AppForge-Instance": token})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=1) as response:
            return url if response.status == 204 else None
    except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError):
        return None


def _backup_database(database, path):
    backup_dir = path / "backups"
    backup_dir.mkdir(exist_ok=True)
    target = backup_dir / (time.strftime("before-migration-%Y%m%d-%H%M%S-") + secrets.token_hex(4) + ".sqlite3")
    with target.open("xb"):
        pass
    try:
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as source, sqlite3.connect(str(target)) as dest:
            source.backup(dest)
    except Exception:
        # Preserve the attempted backup as evidence along with the original.
        raise RuntimeError(f"Database backup failed; original preserved. Attempt: {target}") from None
    return target


def _initialize(path, state, secret):
    from config import offline_context
    offline_context.data_dir, offline_context.secret_key = path, secret
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.offline_settings"
    import django
    django.setup()
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    database = path / "app.sqlite3"
    existed = database.exists()
    executor = MigrationExecutor(connection)
    known_core = {name for app, name in executor.loader.disk_migrations if app == "core"}
    if not set(state.get("core_migrations", [])).issubset(known_core):
        raise RuntimeError("Installation schema is newer or incompatible; startup stopped without changing the database.")
    pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    backup = _backup_database(database, path) if existed and pending else None
    try:
        call_command("migrate", interactive=False, verbosity=0)
    except Exception as exc:
        raise RuntimeError(f"Migration failed; database preserved. Backup: {backup or 'none (new database)'}. {exc}") from exc
    state["core_migrations"] = sorted(
        name for app, name in MigrationExecutor(connection).loader.applied_migrations if app == "core")
    _write_json(path / "installation.json", state)

    # Add missing generated permissions; do not clear user-customized permissions.
    from django.contrib.auth.models import Group, Permission, User
    from django.contrib.contenttypes.models import ContentType
    from core import models
    from core.registry import CRUD_TO_DJANGO, ENTITY_REGISTRY, ROLE_LIST
    for role in ROLE_LIST:
        group, _ = Group.objects.get_or_create(name=role)
        for entity in ENTITY_REGISTRY:
            ct = ContentType.objects.get_for_model(getattr(models, entity.name))
            for letter, action in CRUD_TO_DJANGO.items():
                if letter in entity.permissions.get(role, ""):
                    group.permissions.add(Permission.objects.get(content_type=ct, codename=f"{action}_{entity.model_name}"))

    if not state.get("admin_initialized"):
        if not User.objects.filter(is_superuser=True).exists():
            from django.contrib.auth.password_validation import validate_password
            from django.core.exceptions import ValidationError
            if not sys.stdin.isatty():
                raise RuntimeError("First-run administrator setup requires an interactive console for hidden password entry.")
            print("First run: create an administrator. Password input is hidden.", flush=True)
            while True:
                username = input("Administrator username: ").strip()
                if not username or User.objects.filter(username=username).exists():
                    print("Choose a nonempty, unused username.")
                    continue
                user = User(username=username, is_staff=True, is_superuser=True)
                try:
                    user.full_clean(exclude=["password"])
                    password = getpass.getpass("Password: ")
                    confirmation = getpass.getpass("Confirm password: ")
                    if password != confirmation:
                        print("Passwords do not match.")
                        continue
                    validate_password(password, user)
                except ValidationError as exc:
                    print(" ".join(exc.messages))
                    continue
                User.objects.create_superuser(username=username, password=password)
                break
        state["admin_initialized"] = True
        _write_json(path / "installation.json", state)


def _serve(path, port, open_browser):
    from django.core.wsgi import get_wsgi_application
    from waitress import create_server
    application = get_wsgi_application()
    token = secrets.token_hex(32)

    def app(environ, start_response):
        if (environ.get("PATH_INFO") == "/__appforge_instance__" and
                secrets.compare_digest(environ.get("HTTP_X_APPFORGE_INSTANCE", ""), token)):
            start_response("204 No Content", [("Content-Length", "0")])
            return [b""]
        return application(environ, start_response)

    server = create_server(app, host="127.0.0.1", port=port, trusted_proxy=None,
                           clear_untrusted_proxy_headers=True)
    actual_port = server.effective_port
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    shutdown = threading.Event()

    def wait_for_enter():
        if sys.stdin.readline():
            shutdown.set()

    threading.Thread(target=wait_for_enter, daemon=True).start()
    metadata = {"port": int(actual_port), "token": token}
    _write_json(path / "instance.json", metadata)
    try:
        url = None
        for _ in range(50):
            url = _existing_url(path)
            if url:
                break
            time.sleep(0.1)
        if not url:
            raise RuntimeError("Local server did not become ready.")
        print(f"Application ready at {url}", flush=True)
        print("Keep this window open. Press Enter or Ctrl+C to stop; closing the browser does not stop the server.", flush=True)
        if open_browser:
            webbrowser.open(url)
        while thread.is_alive() and not shutdown.is_set():
            thread.join(0.5)
    finally:
        server.close()
        (path / "instance.json").unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="Local port (default: select an available port)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the default browser")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    lock = None
    try:
        identity = _identity()
        # Lock directory creation and metadata validation use the same per-ID location.
        local = os.environ.get("LOCALAPPDATA")
        if not local or not Path(local).is_absolute() or not Path(local).is_dir():
            raise RuntimeError("LOCALAPPDATA must name an available absolute directory.")
        path = Path(local) / "AppForgeApps" / identity["application_id"]
        path.mkdir(parents=True, exist_ok=True)
        lock = InstanceLock(path)
        if not lock.acquire():
            for _ in range(50):
                url = _existing_url(path)
                if url:
                    print(f"Already running at {url}", flush=True)
                    if not args.no_browser:
                        webbrowser.open(url)
                    return 0
                time.sleep(0.1)
            raise RuntimeError("Another instance is starting or its local server cannot be reached.")
        path, state = _data_dir(identity)
        handler = RotatingFileHandler(path / "app.log", maxBytes=256 * 1024, backupCount=3, encoding="utf-8")
        logging.getLogger("appforge.offline").addHandler(handler)
        _initialize(path, state, _secret(path))
        _serve(path, args.port, not args.no_browser)
        return 0
    except KeyboardInterrupt:
        print("Application stopped.", flush=True)
        return 0
    except Exception as exc:
        logging.getLogger("appforge.offline").error("Startup failed: %s", type(exc).__name__)
        print(f"Startup failed: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        if lock:
            lock.close()


if __name__ == "__main__":
    sys.exit(main())
