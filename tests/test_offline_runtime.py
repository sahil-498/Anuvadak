"""Real generated-app, local-only source launcher integration checks."""
import http.cookiejar
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from generator.generate import generate_project
from generator.spec_schema import AppSpec

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Synthetic!Offline-Test-8429"
RUNTIME_PYTHON = os.environ.get("APPFORGE_OFFLINE_TEST_PYTHON", sys.executable)


@pytest.fixture
def runtime(tmp_path):
    spec = AppSpec.model_validate_json((ROOT / "examples/sales_inventory.json").read_text(encoding="utf-8"))
    project = generate_project(spec, tmp_path / "project with spaces", base_dir=tmp_path)
    local = tmp_path / "local user data"
    local.mkdir()
    guard = tmp_path / "network guard"
    guard.mkdir()
    # The launcher has no legitimate dotenv/provider import or non-loopback traffic.
    (guard / "sitecustomize.py").write_text('''
import builtins, getpass, socket, sys, os
if not os.environ.get('APPFORGE_TEST_NO_CONSOLE'):
    sys.stdin.isatty = lambda: True
real_import = builtins.__import__
def guarded_import(name, *args, **kwargs):
    if name.split('.')[0] in {'dotenv', 'groq', 'google'}:
        raise RuntimeError('forbidden provider or dotenv import')
    return real_import(name, *args, **kwargs)
builtins.__import__ = guarded_import
real_open = builtins.open
def guarded_open(file, *args, **kwargs):
    if str(file).replace('\\\\', '/').split('/')[-1] == '.env':
        raise RuntimeError('dotenv file read')
    return real_open(file, *args, **kwargs)
builtins.open = guarded_open
real_connect = socket.socket.connect
def guarded_connect(self, address):
    if not isinstance(address, tuple) or address[0] != '127.0.0.1':
        raise RuntimeError('outbound network blocked')
    return real_connect(self, address)
socket.socket.connect = guarded_connect
real_connect_ex = socket.socket.connect_ex
def guarded_connect_ex(self, address):
    if not isinstance(address, tuple) or address[0] != '127.0.0.1':
        raise RuntimeError('outbound network blocked')
    return real_connect_ex(self, address)
socket.socket.connect_ex = guarded_connect_ex
real_getaddrinfo = socket.getaddrinfo
def guarded_getaddrinfo(host, *args, **kwargs):
    if host != '127.0.0.1':
        raise RuntimeError('external DNS blocked')
    return real_getaddrinfo(host, *args, **kwargs)
socket.getaddrinfo = guarded_getaddrinfo
real_sendto = socket.socket.sendto
def guarded_sendto(self, data, *args):
    if not isinstance(args[-1], tuple) or args[-1][0] != '127.0.0.1':
        raise RuntimeError('outbound datagram blocked')
    return real_sendto(self, data, *args)
socket.socket.sendto = guarded_sendto
import waitress
real_server = waitress.create_server
def guarded_server(*args, **kwargs):
    assert kwargs.get('host') == '127.0.0.1'
    assert kwargs.get('trusted_proxy') is None
    return real_server(*args, **kwargs)
waitress.create_server = guarded_server
getpass.getpass = lambda prompt='': 'Synthetic!Offline-Test-8429'
''', encoding="utf-8")
    # No inherited paths, database, provider or Django configuration in the child.
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env.update({"LOCALAPPDATA": str(local), "PYTHONPATH": str(guard),
                "DJANGO_SETTINGS_MODULE": "hostile.settings", "DATABASE_URL": "sqlite:///hostile.sqlite3",
                "SECRET_KEY": "hostile", "ADMIN_USERNAME": "hostile", "ADMIN_PASSWORD": "hostile",
                "GROQ_API_KEY": "synthetic-provider-value", "PYTHONUNBUFFERED": "1"})
    identity = json.loads((project / "appforge-offline.json").read_text(encoding="utf-8"))
    data = local / "AppForgeApps" / identity["application_id"]
    return project, local, env, data, tmp_path


def start(runtime, username=None, port=0, browser=False):
    project, _, env, data, cwd = runtime
    command = [RUNTIME_PYTHON, str(project / "offline_launcher.py"), "--port", str(port)]
    if not browser:
        command.append("--no-browser")
    process = subprocess.Popen(command,
                               cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
    if username:
        process.stdin.write(username + "\n")
        process.stdin.flush()
    for _ in range(300):
        if process.poll() is not None:
            output, _ = process.communicate()
            raise AssertionError(f"launcher failed (exit {process.returncode}): {output}")
        try:
            instance = json.loads((data / "instance.json").read_text(encoding="utf-8"))
            url = f"http://127.0.0.1:{instance['port']}/"
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(urllib.request.Request(url + "__appforge_instance__", headers={"X-AppForge-Instance": instance["token"]}), timeout=1) as response:
                if response.status == 204:
                    return process, url
        except (OSError, ValueError, KeyError, urllib.error.URLError):
            time.sleep(0.1)
    process.terminate()
    try:
        output, _ = process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        output, _ = process.communicate()
    raise AssertionError(f"launcher did not become ready (exit {process.returncode}): {output}")


def test_launcher_timeout_reports_child_output(monkeypatch, tmp_path):
    class StalledProcess:
        returncode = None

        def poll(self):
            return None

        def terminate(self):
            self.returncode = 1

        def communicate(self, timeout=None):
            return 'synthetic startup error', None

    monkeypatch.setattr(subprocess, 'Popen', lambda *args, **kwargs: StalledProcess())
    monkeypatch.setattr(time, 'sleep', lambda _: None)
    fake_runtime = (tmp_path, tmp_path, {}, tmp_path / 'data', tmp_path)
    with pytest.raises(AssertionError, match=r'launcher did not become ready \(exit 1\): synthetic startup error'):
        start(fake_runtime)


def stop(process):
    process.stdin.write("\n")
    process.stdin.flush()
    output, _ = process.communicate(timeout=15)
    assert process.returncode == 0, output
    return output


def client():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def get(opener, url):
    with opener.open(url, timeout=5) as response:
        return response.read().decode("utf-8")


def post(opener, url, page, values):
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page).group(1)
    body = urllib.parse.urlencode({**values, "csrfmiddlewaretoken": token}).encode()
    with opener.open(urllib.request.Request(url, data=body, headers={"Referer": url}), timeout=5) as response:
        return response.read().decode("utf-8")


def login(opener, url):
    page = get(opener, url + "accounts/login/")
    return post(opener, url + "accounts/login/", page, {"username": "offlineadmin", "password": PASSWORD})


def test_real_launcher_sales_workflow_restart_and_duplicate(runtime):
    project, _, env, data, cwd = runtime
    generated_db = project / "db.sqlite3"
    generated_db_before = generated_db.read_bytes() if generated_db.exists() else None
    process, url = start(runtime, "offlineadmin")
    try:
        secret = (data / "secret.key").read_bytes()
        duplicate = subprocess.run([RUNTIME_PYTHON, str(project / "offline_launcher.py"), "--no-browser"],
                                   cwd=cwd, env=env, text=True, capture_output=True, timeout=15)
        assert duplicate.returncode == 0 and "Already running" in duplicate.stdout
        opener = client()
        assert "SalesInventory" in login(opener, url)
        assert "--bg:" in get(opener, url + "static/theme.css")
        assert "@import" not in get(opener, url + "static/css/app.css")
        assert get(opener, url + "static/admin/js/core.js")
        with pytest.raises(urllib.error.HTTPError) as denied:
            opener.open(urllib.request.Request(url, headers={"Host": "example.invalid"}), timeout=5)
        assert denied.value.code == 400
        with opener.open(urllib.request.Request(url, headers={"X-Forwarded-Host": "example.invalid", "X-Forwarded-Proto": "https"}), timeout=5) as forwarded:
            assert forwarded.status == 200
        page = get(opener, url + "product/new/")
        invalid = post(opener, url + "product/new/", page, {"name": "Invalid stock", "stock": "-1"})
        assert "Stock cannot be negative" in invalid
        post(opener, url + "product/new/", page, {"name": "Offline pencil", "stock": "5"})
        page = get(opener, url + "order/new/")
        post(opener, url + "order/new/", page, {"reference": "S-1", "placed_on": "2026-11-03"})
        page = get(opener, url + "orderline/new/")
        post(opener, url + "orderline/new/", page, {"order": "1", "product": "1", "quantity": "2", "unit_price": "1.25"})
        page = get(opener, url + "order/1/")
        post(opener, url + "order/1/transition/confirm/", page, {"revision": "1"})
        with sqlite3.connect(data / "app.sqlite3") as db:
            assert db.execute("select name, stock from core_product").fetchone() == ("Offline pencil", 3)
            assert db.execute("select status from core_order").fetchone() == ("confirmed",)
            assert db.execute("select count(*) from auth_user where is_superuser=1").fetchone() == (1,)
            # A permission added by the operator must not be cleared by role setup.
            db.execute("insert into auth_group_permissions(group_id, permission_id) select g.id, p.id from auth_group g, auth_permission p join django_content_type c on c.id=p.content_type_id where g.name='sales' and c.app_label='auth' and p.codename='view_user'")
        unprivileged = client()
        signup = get(unprivileged, url + "accounts/signup/")
        post(unprivileged, url + "accounts/signup/", signup, {"username": "viewer", "email": "", "password1": PASSWORD, "password2": PASSWORD})
        denied_page = get(unprivileged, url + "product/")
        assert "permission to do that" in denied_page
        assert "Offline pencil" not in denied_page
    finally:
        stop(process)
    assert (data / "secret.key").read_bytes() == secret
    process, url = start(runtime)
    try:
        opener = client()
        login(opener, url)
        assert "Offline pencil" in get(opener, url + "product/")
        assert (data / "secret.key").read_bytes() == secret
        with sqlite3.connect(data / "app.sqlite3") as db:
            assert db.execute("select stock from core_product").fetchone() == (3,)
            assert db.execute("select count(*) from auth_group where name='sales'").fetchone() == (1,)
            assert db.execute("select count(*) from auth_group_permissions gp join auth_group g on gp.group_id=g.id join auth_permission p on gp.permission_id=p.id join django_content_type c on c.id=p.content_type_id where g.name='sales' and c.app_label='auth' and p.codename='view_user'").fetchone() == (1,)
    finally:
        stop(process)
    assert not (cwd / "hostile.sqlite3").exists()
    assert (generated_db.read_bytes() if generated_db.exists() else None) == generated_db_before


def test_independent_identities_and_copy(runtime):
    project, _, _, _, tmp_path = runtime
    spec = AppSpec.model_validate_json((ROOT / "examples/sales_inventory.json").read_text(encoding="utf-8"))
    other = generate_project(spec, tmp_path / "other", base_dir=tmp_path)
    copy = tmp_path / "copy"
    shutil.copytree(project, copy)
    identity = json.loads((project / "appforge-offline.json").read_text())
    assert identity == json.loads((copy / "appforge-offline.json").read_text())
    assert identity["application_id"] != json.loads((other / "appforge-offline.json").read_text())["application_id"]


def test_stale_metadata_and_occupied_port(runtime):
    process, _ = start(runtime, "offlineadmin")
    stop(process)
    project, _, env, data, cwd = runtime
    (data / "instance.json").write_text('{"port": 1, "token": "stale"}', encoding="utf-8")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        result = subprocess.run([RUNTIME_PYTHON, str(project / "offline_launcher.py"), "--no-browser", "--port", str(port)],
                                cwd=cwd, env=env, text=True, input="", capture_output=True, timeout=30)
        assert result.returncode != 0 and "Startup failed" in result.stderr
        assert sock.getsockname()[1] == port
    process, _ = start(runtime)
    stop(process)


def test_migration_failure_keeps_database_and_backup(runtime):
    process, _ = start(runtime, "offlineadmin")
    stop(process)
    project, _, env, data, cwd = runtime
    with sqlite3.connect(data / "app.sqlite3") as db:
        db.execute("insert into core_product(name, stock) values (?, ?)", ("Preserve", 7))
    migration = project / "core/migrations/0002_offline_failure.py"
    migration.write_text('''from django.db import migrations\ndef fail(apps, schema_editor):\n    raise RuntimeError("intentional migration failure")\nclass Migration(migrations.Migration):\n    dependencies = [("core", "0001_initial")]\n    operations = [migrations.RunPython(fail)]\n''', encoding="utf-8")
    result = subprocess.run([RUNTIME_PYTHON, str(project / "offline_launcher.py"), "--no-browser"],
                            cwd=cwd, env=env, text=True, input="", capture_output=True, timeout=30)
    assert result.returncode != 0 and "Migration failed" in result.stderr
    backups = list((data / "backups").glob("*.sqlite3"))
    assert len(backups) == 1
    for database in [data / "app.sqlite3", backups[0]]:
        with sqlite3.connect(database) as db:
            assert db.execute("select name, stock from core_product").fetchone() == ("Preserve", 7)


def test_first_run_rejects_weak_password_and_remembers_setup(runtime):
    _, _, env, data, _ = runtime
    guard = Path(env["PYTHONPATH"]) / "sitecustomize.py"
    with guard.open("a", encoding="utf-8") as stream:
        stream.write("\npasswords = iter(['12345678', '12345678', 'Synthetic!Offline-Test-8429', 'Synthetic!Offline-Test-8429'])\ngetpass.getpass = lambda prompt='': next(passwords)\n")
    process, _ = start(runtime, "offlineadmin\nofflineadmin")
    output = stop(process)
    assert "too common" in output.lower() or "entirely numeric" in output.lower()
    assert json.loads((data / "installation.json").read_text())["admin_initialized"] is True
    with sqlite3.connect(data / "app.sqlite3") as db:
        assert db.execute("select count(*) from auth_user where is_superuser=1").fetchone() == (1,)


def test_missing_secret_stops_without_recreating_database(runtime):
    process, _ = start(runtime, "offlineadmin")
    stop(process)
    project, _, env, data, cwd = runtime
    database_before = (data / "app.sqlite3").read_bytes()
    (data / "secret.key").unlink()
    result = subprocess.run([RUNTIME_PYTHON, str(project / "offline_launcher.py"), "--no-browser"],
                            cwd=cwd, env=env, text=True, input="", capture_output=True, timeout=30)
    assert result.returncode != 0 and "missing" in result.stderr.lower()
    assert (data / "app.sqlite3").read_bytes() == database_before
    assert not (data / "secret.key").exists()


def test_browser_is_opened_only_after_ready(runtime):
    _, local, env, _, _ = runtime
    guard = Path(env["PYTHONPATH"]) / "sitecustomize.py"
    with guard.open("a", encoding="utf-8") as stream:
        stream.write('''\nimport os, pathlib, urllib.request, webbrowser\ndef fake_browser(url):\n    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))\n    with opener.open(url, timeout=3) as response:\n        assert response.status == 200\n    (pathlib.Path(os.environ['LOCALAPPDATA']) / 'browser-ready').write_text(url)\n    return True\nwebbrowser.open = fake_browser\n''')
    process, url = start(runtime, "offlineadmin", browser=True)
    try:
        marker = local / "browser-ready"
        for _ in range(50):
            if marker.exists():
                break
            time.sleep(0.1)
        assert marker.read_text() == url
    finally:
        stop(process)


def test_first_run_requires_interactive_console(runtime):
    project, _, env, data, cwd = runtime
    env["APPFORGE_TEST_NO_CONSOLE"] = "1"
    result = subprocess.run([RUNTIME_PYTHON, str(project / "offline_launcher.py"), "--no-browser"],
                            cwd=cwd, env=env, text=True, input="", capture_output=True, timeout=30)
    assert result.returncode != 0 and "interactive console" in result.stderr
    assert not json.loads((data / "installation.json").read_text())["admin_initialized"]
