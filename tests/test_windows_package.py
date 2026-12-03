import json
import io
import subprocess
from pathlib import Path
import zipfile

import pytest

from generator import offline_package as package
from generator.generate import generate_project
from generator.spec_schema import AppSpec

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def generated(tmp_path):
    spec = AppSpec.model_validate_json((ROOT / "examples/sales_inventory.json").read_text(encoding="utf-8"))
    project = generate_project(spec, tmp_path / "input with spaces", base_dir=tmp_path)
    output = tmp_path / "output with spaces"
    output.mkdir()
    return project, output


def test_windows_signs_and_verifies_before_reporting_success(tmp_path, monkeypatch):
    tool = tmp_path / "signtool.exe"
    tool.touch()
    executable = tmp_path / "Launcher.exe"
    executable.touch()
    signing = package._signing_options((tool, "a" * 40, "https://timestamp.example.test"))
    commands = []

    def fake_tool(command, **kwargs):
        assert kwargs["check"] and kwargs["timeout"] == 120
        commands.append(command)
        if command[1] == "verify" and len(commands) > 2:
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(package.subprocess, "run", fake_tool)
    package._sign_executable(executable, signing)
    assert [command[1] for command in commands] == ["sign", "verify"]
    assert commands[0][-1] == commands[1][-1] == str(executable)
    assert "/sha1" in commands[0] and "/tw" in commands[1]
    with pytest.raises(RuntimeError, match="verification failed"):
        package._sign_executable(executable, signing)
    with pytest.raises(ValueError, match="thumbprint"):
        package._signing_options((tool, None, "https://timestamp.example.test"))


def test_platform_rejection(monkeypatch):
    monkeypatch.setattr(package.sys, "platform", "linux")
    with pytest.raises(RuntimeError, match="Windows x64"):
        package._platform_check()


def test_allowlist_preserves_identity_and_excludes_other_files(generated):
    project, _ = generated
    (project / "db.sqlite3").write_bytes(b"development database")
    (project / "secret.key").write_bytes(b"synthetic secret")
    (project / "hook-evil.py").write_text("raise RuntimeError('must not execute')")
    (project / "static" / "secret.txt").write_text("synthetic")
    (project / "templates" / "private.txt").write_text("synthetic")
    files = package._project_files(project)
    assert "appforge-offline.json" in files
    assert "OFFLINE_README.md" in files
    assert "core/migrations/0001_initial.py" in files
    assert "core/message_storage.py" in files
    assert "core/session_backend.py" in files
    assert "templates/base.html" in files
    assert "static/theme.css" in files
    assert not {"db.sqlite3", "secret.key", "hook-evil.py", "static/.env.test", "static/secret.txt", "templates/private.txt"}.intersection(files)
    identity = package._identity(project)
    assert identity["application_id"] == json.loads((project / "appforge-offline.json").read_text())["application_id"]


def test_invalid_metadata_and_missing_layout(generated):
    project, _ = generated
    (project / "appforge-offline.json").write_text('{"format": 1, "application_id": "../bad", "display_name": "Sales"}')
    with pytest.raises(ValueError, match="identity"):
        package._identity(project)
    (project / "appforge-offline.json").write_text(json.dumps({"format": 1, "application_id": "af181c01-ffef-45df-8555-1780fca7dc49", "display_name": "Sales", "extra": "unexpected"}))
    with pytest.raises(ValueError, match="identity"):
        package._identity(project)
    (project / "core" / "models.py").unlink()
    with pytest.raises(ValueError, match="project file"):
        package._project_files(project)


def test_output_paths_and_failed_build_preserve_existing(monkeypatch, generated, tmp_path):
    project, output = generated
    monkeypatch.setattr(package, "_platform_check", lambda: None)
    monkeypatch.setattr(package, "_versions", lambda: package.VERSIONS)
    target = output / "SalesInventory-Windows-x64.zip"
    target.write_bytes(b"existing output")
    original_files = {name: (project / name).read_bytes() for name in package._project_files(project)}
    with pytest.raises(FileExistsError):
        package.build(project, output)
    with pytest.raises(ValueError, match="safe directory"):
        package.build(project, project)
    # Supply a tiny trusted Django tree: only the mocked failure path is tested.
    django = tmp_path / "django"
    (django / "contrib/admin/static").mkdir(parents=True)
    (django / "contrib/admin/static/fixture.js").write_text("")
    (django / "__init__.py").write_text("")
    monkeypatch.setattr(package.importlib.util, "find_spec", lambda name: type("S", (), {"origin": str(django / "__init__.py")})())
    monkeypatch.setattr(package, "_run", lambda *_: (_ for _ in ()).throw(RuntimeError("synthetic build failure")))
    with pytest.raises(RuntimeError, match="synthetic build failure"):
        package.build(project, output, replace=True)
    assert target.read_bytes() == b"existing output"
    assert sorted(p.name for p in output.iterdir()) == [target.name]
    assert original_files == {name: (project / name).read_bytes() for name in package._project_files(project)}


def test_archive_rejects_unsafe_member(tmp_path):
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../escape", "bad")
    with pytest.raises(RuntimeError, match="unsafe path"):
        package._validate_archive(archive, {"display_name": "Example", "application_id": "unused"})


@pytest.mark.parametrize("missing", ["_internal/core/message_storage.py", "_internal/core/session_backend.py"])
def test_archive_requires_offline_session_and_message_modules(tmp_path, missing):
    archive = tmp_path / "incomplete.zip"
    top = "Example/"
    names = ["Example.exe", "OFFLINE_README.md", "SOURCE_OFFLINE_README.md", "PACKAGE_MANIFEST.json",
             "LICENSE_NOTICES.txt", "_internal/appforge-offline.json", "_internal/templates/base.html",
             "_internal/static/theme.css", "_internal/static/css/app.css", "_internal/core/migrations/0001_initial.py",
             "_internal/core/management/commands/setup_roles.py", "_internal/staticfiles/admin/js/core.js",
             "_internal/django/contrib/auth/common-passwords.txt.gz", "_internal/django/contrib/admin/templates/admin/base.html",
             "_internal/core/message_storage.py", "_internal/core/session_backend.py"]
    with zipfile.ZipFile(archive, "w") as zf:
        for name in names:
            if name != missing:
                zf.writestr(top + name, b"MZ" if name.endswith(".exe") else b"{}")
    with pytest.raises(RuntimeError, match="missing required application resources"):
        package._validate_archive(archive, {"display_name": "Example", "application_id": "unused"})


def test_build_timeout_stops_process_tree(monkeypatch, tmp_path):
    class Process:
        pid = 12345
        stderr = io.BytesIO()
        waits = 0
        def wait(self, timeout=None):
            self.waits += 1
            if self.waits == 1:
                raise subprocess.TimeoutExpired("pyinstaller", timeout)
            return -1
        def kill(self):
            self.killed = True
    process = Process()
    stopped = []
    monkeypatch.setattr(package.subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(package.subprocess, "run", lambda args, **kwargs: stopped.append(args))
    with pytest.raises(RuntimeError, match="timed out"):
        package._run(["pyinstaller"], tmp_path)
    assert process.waits == 2
    if package.os.name == "nt":
        assert stopped[0][:3] == ["taskkill", "/PID", "12345"]
    else:
        assert process.killed


def test_child_environment_excludes_sensitive_settings(monkeypatch, tmp_path):
    for name in ("GROQ_API_KEY", "DATABASE_URL", "DJANGO_SETTINGS_MODULE", "PYTHONPATH", "SECRET_KEY"):
        monkeypatch.setenv(name, "synthetic-value")
    env = package._child_env(tmp_path)
    assert "synthetic-value" not in env.values()
    assert env["LOCALAPPDATA"] == str(tmp_path)
    assert env["USERPROFILE"] == str(tmp_path)
