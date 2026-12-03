"""Build a Windows one-folder distribution from a trusted generated project."""
from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
from collections import deque
from datetime import datetime, timezone
import uuid
import zipfile
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / "scripts" / "offline_hooks"
VERSIONS = {"PyInstaller": "6.16.0", "Django": "6.1.4", "whitenoise": "6.12.0", "waitress": "3.0.2",
            "asgiref": "3.13.0", "sqlparse": "0.6.1", "tzdata": "2026.6", "altgraph": "0.17.5",
            "packaging": "26.3", "pefile": "2023.2.7", "pyinstaller-hooks-contrib": "2026.9",
            "pywin32-ctypes": "0.2.3", "setuptools": "84.2.1"}
TIMEOUT = 600
PROJECT_FILES = {
    "offline_launcher.py", "OFFLINE_README.md", "appforge-offline.json", "config/__init__.py", "config/offline_context.py",
    "config/offline_settings.py", "config/urls.py", "config/wsgi.py", "core/__init__.py", "core/admin.py",
    "core/apps.py", "core/business.py", "core/calculations.py", "core/context_processors.py", "core/forms.py",
    "core/message_storage.py", "core/session_backend.py", "core/models.py", "core/registry.py", "core/report_specs.py", "core/reports.py", "core/urls.py", "core/views.py",
    "core/management/__init__.py", "core/management/commands/__init__.py",
    "core/management/commands/setup_roles.py", "core/migrations/__init__.py",
    "core/templatetags/__init__.py", "core/templatetags/core_tags.py",
    "templates/base.html", "templates/registration/login.html", "static/theme.css", "static/css/app.css",
}
ASSET_SUFFIXES = {".html", ".txt", ".css", ".js", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".woff", ".woff2", ".ico"}


def _is_link(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _platform_check():
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"} or struct.calcsize("P") != 8:
        raise RuntimeError("Windows x64 and 64-bit Python are required for this build.")


def _versions():
    found = {}
    for name, expected in VERSIONS.items():
        try:
            found[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError as exc:
            raise RuntimeError(f"Missing build dependency {name}=={expected}; install requirements-offline-build.txt.") from exc
        if found[name] != expected:
            raise RuntimeError(f"Build requires {name}=={expected}; found {found[name]}.")
    return found


def _project_files(project):
    if not project.is_dir() or _is_link(project):
        raise ValueError("Project must be an existing, non-symlink directory.")
    files = set(PROJECT_FILES)
    for tree in ("templates", "static"):
        directory = project / tree
        if not directory.is_dir() or _is_link(directory):
            raise ValueError(f"Missing or unsafe {tree} directory.")
        trusted = ROOT / "templates_src" / tree
        allowed_assets = set()
        for source in trusted.rglob("*"):
            if source.is_file() and "__pycache__" not in source.parts:
                relative = source.relative_to(trusted).as_posix()
                allowed_assets.add(relative[:-3] if relative.endswith(".j2") else relative)
        if tree == "static":
            allowed_assets.add("theme.css")
        for path in directory.rglob("*"):
            if _is_link(path):
                raise ValueError("Symlinks are not allowed in included project assets.")
            if path.is_file() and path.suffix.lower() in ASSET_SUFFIXES and path.relative_to(directory).as_posix() in allowed_assets:
                files.add(path.relative_to(project).as_posix())
    migrations = project / "core" / "migrations"
    if not migrations.is_dir() or _is_link(migrations):
        raise ValueError("Missing or unsafe generated migrations directory.")
    for path in migrations.iterdir():
        if _is_link(path):
            raise ValueError("Symlinks are not allowed in migrations.")
        if path.is_file() and re.fullmatch(r"[0-9]{4}_[a-z0-9_]+\.py", path.name):
            files.add(path.relative_to(project).as_posix())
    if not any(re.fullmatch(r"core/migrations/[0-9]{4}_[a-z0-9_]+\.py", name) for name in files):
        raise ValueError("Generated migration files are required.")
    for name in files:
        item = project / name
        if not item.is_file() or any(_is_link(part) for part in [item, *list(item.parents)[:len(Path(name).parts)-1]]):
            raise ValueError(f"Missing or unsafe project file: {name}")
    return sorted(files)


def _identity(project):
    try:
        data = json.loads((project / "appforge-offline.json").read_text(encoding="utf-8"))
        ident, name = data["application_id"], data["display_name"]
        reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
        if set(data) != {"format", "application_id", "display_name"} or type(data.get("format")) is not int or data["format"] != 1 or str(uuid.UUID(ident)) != ident or not re.fullmatch(r"[A-Z][A-Za-z0-9]{0,40}", name) or name.upper() in reserved:
            raise ValueError
        return {"application_id": ident, "display_name": name}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid or missing application identity metadata.") from exc


def _child_env(attempt):
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT"}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    for name in ("TEMP", "TMP", "TMPDIR", "LOCALAPPDATA", "APPDATA", "USERPROFILE", "PYINSTALLER_CONFIG_DIR"):
        env[name] = str(attempt)
    env.update({"PYTHONNOUSERSITE": "1", "PYTHON_DOTENV_DISABLED": "1"})
    return env


def _run(cmd, attempt, *, signing_profile=False):
    env = _child_env(attempt)
    if signing_profile:
        env.update({key: value for key, value in os.environ.items()
                    if key.upper() in {"USERPROFILE", "APPDATA", "LOCALAPPDATA"}})
    process = subprocess.Popen(cmd, cwd=attempt, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
    tail = deque(maxlen=4)
    def drain():
        while chunk := process.stderr.read(4096):
            tail.append(chunk)
    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    try:
        code = process.wait(timeout=TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
        else:
            process.kill()
        process.wait()
        reader.join(timeout=2)
        raise RuntimeError("PyInstaller build timed out; no package was published.") from exc
    reader.join(timeout=2)
    if code:
        detail = b"".join(tail).decode("utf-8", errors="replace")[-4096:]
        raise RuntimeError(f"PyInstaller failed (exit {code}); no package was published.\n{detail}")


def _license_notices():
    notices = []
    for name in ("PyInstaller", "Django", "whitenoise", "waitress", "asgiref", "sqlparse", "tzdata"):
        dist = importlib.metadata.distribution(name)
        paths = [p for p in (dist.files or ()) if p.name.lower() in {"license", "license.txt", "copying.txt", "copying"}]
        if not paths:
            raise RuntimeError(f"License file missing from installed {name} distribution.")
        notices.append(f"===== {name} {dist.version} =====\n" + dist.locate_file(paths[0]).read_text(encoding="utf-8", errors="replace"))
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if not python_license.is_file():
        raise RuntimeError("Python license file is missing from the build environment.")
    notices.append("===== Python =====\n" + python_license.read_text(encoding="utf-8", errors="replace"))
    django = importlib.metadata.distribution("Django")
    vendored = [p for p in (django.files or ()) if "contrib/admin/static/admin/" in str(p).replace("\\", "/") and p.name.lower().startswith("license")]
    if not vendored:
        raise RuntimeError("Django admin vendor license files are missing.")
    for path in vendored:
        notices.append(f"===== Django bundled asset {path} =====\n" + django.locate_file(path).read_text(encoding="utf-8", errors="replace"))
    return "\n\n".join(notices) + "\n"


def _readme(identity, signed=False):
    signing_note = ("The launcher has a verified Authenticode signature. Check the publisher before running it."
                    if signed else "This experimental launcher is unsigned. Windows may display publisher warnings.")
    return f"""{identity['display_name']} Windows offline application

Extract the entire ZIP and keep the EXE and its _internal folder together.
Double-click {identity['display_name']}.exe. On first launch create an administrator
in the console; password input is hidden and Django password rules apply.
The application opens only on this computer via 127.0.0.1. Keep the console
open; press Enter or Ctrl+C to stop. Closing the browser does not stop it.
Starting another copy with the same application ID reopens the running instance.

Data: %LOCALAPPDATA%\\AppForgeApps\\{identity['application_id']}\\
The database, media, persistent secret, logs and installation metadata remain
there on restart. Copies of this application ID share that installation.
Back up the complete data folder. Before pending migrations the launcher creates
a SQLite backup; on migration failure it stops and preserves both files. Do not
delete them to recover. General upgrades and downgrades are not supported.

{signing_note}
The package contains selected project source files. Do not put credentials or
private data in those files. Package only trusted AppForge-generated projects;
the build process is not an OS sandbox. Frozen runtime is tested only on the build
machine; compatibility on a clean machine or another Windows version is not guaranteed.
"""


def _validate_archive(path, identity):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise RuntimeError("Package contains duplicate paths.")
        for name in names:
            parts = PurePosixPath(name)
            if parts.is_absolute() or ".." in parts.parts or "\\" in name or ":" in name:
                raise RuntimeError("Package contains an unsafe path.")
        top = identity["display_name"] + "/"
        required = [f"{top}{identity['display_name']}.exe", top + "OFFLINE_README.md", top + "SOURCE_OFFLINE_README.md", top + "PACKAGE_MANIFEST.json",
                    top + "LICENSE_NOTICES.txt", top + "_internal/appforge-offline.json", top + "_internal/templates/base.html",
                    top + "_internal/static/theme.css", top + "_internal/static/css/app.css",
                    top + "_internal/core/migrations/0001_initial.py", top + "_internal/core/management/commands/setup_roles.py",
                    top + "_internal/core/message_storage.py", top + "_internal/core/session_backend.py",
                    top + "_internal/staticfiles/admin/js/core.js", top + "_internal/django/contrib/auth/common-passwords.txt.gz",
                    top + "_internal/django/contrib/admin/templates/admin/base.html"]
        if any(name not in names for name in required):
            raise RuntimeError("Package is missing required application resources.")
        if json.loads(archive.read(top + "_internal/appforge-offline.json"))["application_id"] != identity["application_id"]:
            raise RuntimeError("Package identity does not match the input project.")
        if archive.read(required[0])[:2] != b"MZ" or archive.testzip() is not None:
            raise RuntimeError("Package executable or archive is invalid.")
        for name in names:
            base = PurePosixPath(name).name.lower()
            if base == ".env" or base.startswith(".env.") or base.endswith((".sqlite3", ".db", ".pyc")) or base == "secret.key" or "__pycache__" in PurePosixPath(name).parts:
                raise RuntimeError("Package contains a prohibited runtime or development file.")
        manifest = json.loads(archive.read(top + "PACKAGE_MANIFEST.json"))
        hashes = manifest.get("sha256", {})
        if manifest.get("application_id") != identity["application_id"] or set(hashes) != {name[len(top):] for name in names if name != top + "PACKAGE_MANIFEST.json"}:
            raise RuntimeError("Package manifest does not match its contents.")
        for relative, expected in hashes.items():
            digest = hashlib.sha256()
            with archive.open(top + relative) as member:
                for chunk in iter(lambda: member.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != expected:
                raise RuntimeError("Package content hash does not match the manifest.")


def _signing_options(signing):
    if signing is None:
        return None
    tool, thumbprint, timestamp_url = signing
    tool = Path(tool) if tool else None
    if (tool is None or not tool.is_absolute() or tool.name.lower() != "signtool.exe"
            or not tool.is_file() or _is_link(tool)):
        raise ValueError("An absolute path to Windows SDK signtool.exe is required.")
    if not isinstance(thumbprint, str) or not re.fullmatch(r"[A-Fa-f0-9]{40}", thumbprint):
        raise ValueError("A signing certificate thumbprint is required.")
    url = urlsplit(timestamp_url or "")
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment:
        raise ValueError("An HTTPS RFC 3161 timestamp URL is required.")
    return str(tool), thumbprint.upper(), timestamp_url


def _sign_executable(executable, signing):
    tool, thumbprint, timestamp_url = signing
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    commands = [
        [tool, "sign", "/sha1", thumbprint, "/fd", "SHA256", "/tr", timestamp_url, "/td", "SHA256", str(executable)],
        [tool, "verify", "/pa", "/tw", str(executable)],
    ]
    for command in commands:
        try:
            subprocess.run(command, env=env, check=True, timeout=120, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            raise RuntimeError("Windows signing or signature verification failed.") from None


def build(project_dir, output_dir, *, replace=False, signing=None):
    _platform_check()
    versions = _versions()
    signing = _signing_options(signing)
    original = Path(project_dir).absolute()
    if _is_link(original):
        raise ValueError("Project root must not be a symlink.")
    project = original.resolve()
    output_path = Path(output_dir).absolute()
    if _is_link(output_path):
        raise ValueError("Output directory must not be a symlink or junction.")
    output = output_path.resolve()
    if not output.is_dir() or output == project or output.is_relative_to(project) or project.is_relative_to(output) or output == ROOT or ROOT.is_relative_to(output):
        raise ValueError("Output must be an existing safe directory outside the project and repository root.")
    if output.is_relative_to(ROOT) and output.relative_to(ROOT).parts[0] not in {".tmp", ".cache", "generated_output"}:
        raise ValueError("Within the repository, output must be in .tmp, .cache or generated_output.")
    files = _project_files(project)
    identity = _identity(project)
    target = output / (identity["display_name"] + "-Windows-x64.zip")
    if target.exists() and not replace:
        raise FileExistsError(f"Output already exists: {target}; pass --replace to replace it.")

    with tempfile.TemporaryDirectory(prefix="appforge-win-build-") as tmp:
        attempt = Path(tmp)
        stage = attempt / "project"
        stage.mkdir()
        digest = hashlib.sha256()
        for relative in files:
            source = project / relative
            dest = stage / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            content = source.read_bytes()
            digest.update(relative.encode("utf-8") + b"\0" + hashlib.sha256(content).digest())
            dest.write_bytes(content)

        django_dir = Path(importlib.util.find_spec("django").origin).parent
        # Copy only package resources; do not copy site caches or environment files.
        django_stage = attempt / "django"
        for source in django_dir.rglob("*"):
            if source.is_file() and not source.is_symlink() and "__pycache__" not in source.parts and source.suffix.lower() in {".py", ".html", ".txt", ".css", ".js", ".json", ".svg", ".png", ".gif", ".mo", ".woff", ".woff2", ".gz"}:
                dest = django_stage / source.relative_to(django_dir)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dest)
        staticfiles = attempt / "staticfiles"
        shutil.copytree(stage / "static", staticfiles)
        shutil.copytree(django_stage / "contrib/admin/static", staticfiles, dirs_exist_ok=True)
        cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--console", "--noupx",
               "--log-level", "ERROR", "--name", identity["display_name"], "--distpath", str(attempt / "dist"),
               "--workpath", str(attempt / "work"), "--specpath", str(attempt), "--paths", str(stage),
               "--additional-hooks-dir", str(HOOKS), "--copy-metadata", "Django"]
        for name in ("core", "config", "templates", "static"):
            cmd += ["--add-data", f"{stage / name};{name}"]
        cmd += ["--add-data", f"{stage / 'appforge-offline.json'};.", "--add-data", f"{django_stage};django",
                "--add-data", f"{staticfiles};staticfiles"]
        modules = [name[:-3].replace("/", ".") for name in files if name.endswith(".py") and name.startswith(("core/", "config/")) and not name.endswith("/__init__.py")]
        for module in sorted(modules + ["django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles", "django.db.backends.sqlite3", "whitenoise.middleware", "waitress"]):
            cmd += ["--hidden-import", module]
        cmd.append(str(stage / "offline_launcher.py"))
        _run(cmd, attempt)
        bundle = attempt / "dist" / identity["display_name"]
        if not (bundle / f"{identity['display_name']}.exe").is_file():
            raise RuntimeError("PyInstaller did not produce the expected executable.")
        if signing:
            _sign_executable(bundle / f"{identity['display_name']}.exe", signing)
        (bundle / "OFFLINE_README.md").write_text(_readme(identity, signed=bool(signing)), encoding="utf-8")
        shutil.copyfile(stage / "OFFLINE_README.md", bundle / "SOURCE_OFFLINE_README.md")
        (bundle / "LICENSE_NOTICES.txt").write_text(_license_notices(), encoding="utf-8")
        hashes = {p.relative_to(bundle).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(bundle.rglob("*")) if p.is_file()}
        manifest = {"format": 1, **identity, "build_id": str(uuid.uuid4()), "built_at": datetime.now(timezone.utc).isoformat(),
                    "platform": "Windows x64", "python": platform.python_version(), "dependencies": versions,
                    "project_sha256": digest.hexdigest(), "sha256": hashes,
                    "signing": {"status": "verified", "certificate_thumbprint": signing[1]} if signing else {"status": "unsigned"}}
        (bundle / "PACKAGE_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        with tempfile.NamedTemporaryFile(prefix=".appforge-package-", suffix=".tmp", dir=output, delete=False) as temp:
            temporary_zip = Path(temp.name)
        try:
            with zipfile.ZipFile(temporary_zip, "w", zipfile.ZIP_DEFLATED) as archive:
                for file in sorted(bundle.rglob("*")):
                    if file.is_symlink():
                        raise RuntimeError("Build produced a symlink.")
                    if file.is_file():
                        archive.write(file, f"{identity['display_name']}/{file.relative_to(bundle).as_posix()}")
            _validate_archive(temporary_zip, identity)
            if replace:
                os.replace(temporary_zip, target)
            else:
                os.link(temporary_zip, target)
            return target
        finally:
            temporary_zip.unlink(missing_ok=True)
