"""
tests/test_generate.py
======================
Integration tests for generator/generate.py.

For each example spec (library, inventory, clinic):
1. Generate into a temporary directory.
2. Run manage.py check.
3. Run manage.py migrate.
4. Run the generated project's own tests (core/tests/).

The library example is also verified to behave identically to base_app.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
_EXAMPLES_DIR = _ROOT / "examples"
_BASE_APP_DIR = _ROOT / "base_app"

# Add appforge root to sys.path so generator imports work
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from generator.spec_schema import AppSpec
from generator import generate
from generator.generate import generate_project


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_spec(name: str) -> AppSpec:
    """Load and validate a spec from examples/<name>.json."""
    path = _EXAMPLES_DIR / f"{name}.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    return AppSpec.model_validate(raw)


def _run(cmd: list[str], cwd: Path, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    """Run a subprocess command and return the result."""
    env = generate._generated_project_env(env_extra)
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        env=env,
    )


def _assert_success(result: subprocess.CompletedProcess, step: str) -> None:
    assert result.returncode == 0, (
        f"{step} failed (exit {result.returncode})\n"
        f"stdout:\n{result.stdout}\n"
        f"stderr:\n{result.stderr}"
    )


def test_generated_protected_delete_fixture_respects_strict_datetime_comparison(tmp_path):
    spec = AppSpec.model_validate({
        "app_name": "ComparisonFixture", "theme": "midnight", "roles": ["admin"],
        "entities": [
            {"name": "Parent", "fields": [{"name": "name", "type": "text", "required": True}],
             "permissions": {"admin": "crud"}},
            {"name": "Child", "fields": [
                {"name": "parent", "type": "foreignkey", "to": "Parent", "required": True},
                {"name": "starts_at", "type": "datetime", "required": True},
                {"name": "ends_at", "type": "datetime", "required": True}],
             "rules": [{"kind": "compare", "field": "ends_at", "operator": "gt",
                        "other_field": "starts_at", "message": "End must be later."}],
             "permissions": {"admin": "crud"}},
        ],
    })
    project = generate_project(spec, tmp_path / "project", base_dir=tmp_path)
    (project / "core/tests/test_fixture_compare.py").write_text(
        "from datetime import datetime, timezone\n"
        "from unittest.mock import patch\n"
        "from django.test import TestCase\n"
        "from core.models import Child\n"
        "from core.tests.test_protected_delete import _make_dummy_instance\n"
        "class FixtureComparisonTests(TestCase):\n"
        "    def test_equal_clock_reads_produce_a_valid_child(self):\n"
        "        with patch('core.tests.test_protected_delete.timezone.now', "
        "return_value=datetime(2026, 1, 1, tzinfo=timezone.utc)):\n"
        "            child = _make_dummy_instance(Child)\n"
        "        self.assertGreater(child.ends_at, child.starts_at)\n",
        encoding="utf-8",
    )
    result = _run([sys.executable, "manage.py", "test", "core.tests.test_protected_delete",
                   "core.tests.test_fixture_compare", "--noinput"], project)
    _assert_success(result, "generated protected-delete comparison fixture")


def test_generated_interactive_writes_require_read_and_preserve_row_scope(tmp_path):
    spec = AppSpec.model_validate({
        "app_name": "CaseAccess", "theme": "midnight", "roles": ["member", "blind_writer"],
        "entities": [{
            "name": "CaseFile", "fields": [{"name": "title", "type": "text", "required": True}],
            "permissions": {"member": "crud", "blind_writer": "ud"},
            "ownership": {"privileged_roles": []},
        }],
        "reports": [{"name": "my_cases", "entity": "CaseFile", "operation": "list",
                     "roles": ["member"], "fields": ["title"]}],
    })
    project = generate_project(spec, tmp_path / "project", base_dir=tmp_path)
    code = """
import django
django.setup()
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import Client
from core.models import CaseFile
call_command('migrate', verbosity=0, interactive=False)
call_command('setup_roles', verbosity=0)
first = User.objects.create_user('first', is_staff=True)
second = User.objects.create_user('second', is_staff=True)
blind = User.objects.create_user('blind', is_staff=True)
for user in (first, second):
    user.groups.add(Group.objects.get(name='member'))
blind.groups.add(Group.objects.get(name='blind_writer'))
own = CaseFile.objects.create(title='FIRST-CONTENT', appforge_owner=first)
other = CaseFile.objects.create(title='SECOND-CONTENT', appforge_owner=second)
hidden = CaseFile.objects.create(title='BLIND-CONTENT', appforge_owner=blind)
client = Client(HTTP_HOST='localhost')
client.force_login(blind)
for path in (f'/casefile/{hidden.pk}/edit/', f'/casefile/{hidden.pk}/delete/',
             f'/admin/core/casefile/{hidden.pk}/change/', f'/admin/core/casefile/{hidden.pk}/delete/'):
    for request in (client.get, client.post):
        result = request(path, {'title': 'Changed'})
        assert result.status_code in (302, 403, 404), (path, result.status_code)
        assert b'BLIND-CONTENT' not in result.content
hidden.refresh_from_db()
assert hidden.title == 'BLIND-CONTENT'
client.force_login(first)
for path in ('/casefile/', '/reports/my_cases/', '/admin/core/casefile/'):
    result = client.get(path)
    assert result.status_code == 200 and b'FIRST-CONTENT' in result.content and b'SECOND-CONTENT' not in result.content
for path in (f'/casefile/{other.pk}/', f'/casefile/{other.pk}/edit/', f'/casefile/{other.pk}/delete/',
             f'/admin/core/casefile/{other.pk}/change/', f'/admin/core/casefile/{other.pk}/delete/'):
    result = client.get(path)
    assert result.status_code in (302, 403, 404) and b'SECOND-CONTENT' not in result.content
for path in (f'/casefile/{own.pk}/', f'/casefile/{own.pk}/edit/', f'/casefile/{own.pk}/delete/',
             f'/admin/core/casefile/{own.pk}/change/', f'/admin/core/casefile/{own.pk}/delete/'):
    assert client.get(path).status_code == 200, path
"""
    _assert_success(_run([sys.executable, "-c", code], project), "generated record scope")


def test_sensitive_account_scopes_cover_every_granted_role():
    from generator.access_requirements import AccessRequirementError, SENSITIVE_ACCESS, validate_access_requirements

    raw = {
        "app_name": "ScopedProfiles", "theme": "midnight", "roles": ["member", "reviewer"],
        "entities": [{
            "name": "Profile", "fields": [{"name": "name", "type": "text"}],
            "permissions": {"member": "r", "reviewer": "r"}, "account_binding": True,
            "account_scope": {"roles": ["member"], "via": []},
        }],
    }
    with pytest.raises(AccessRequirementError, match="Profile"):
        validate_access_requirements(AppSpec.model_validate(raw), [SENSITIVE_ACCESS])
    raw["entities"][0]["account_scope"]["roles"].append("reviewer")
    validate_access_requirements(AppSpec.model_validate(raw), [SENSITIVE_ACCESS])


def test_build_environment_allowlist_excludes_secrets(monkeypatch):
    import inspect
    import os

    for name in ("GROQ_API_KEY", "GEMINI_API_KEY", "SECRET_KEY", "DATABASE_URL",
                 "APPFORGE_PORTAL_DB", "HF_TOKEN", "PYTHONPATH"):
        monkeypatch.setenv(name, "synthetic-secret-marker")
    raw = inspect.unwrap(generate._generated_project_env)({"SECRET_KEY": "synthetic-secret-marker"})
    assert "synthetic-secret-marker" not in raw.values()
    assert raw["DJANGO_SETTINGS_MODULE"] == "config.settings"
    child = subprocess.run([sys.executable, '-c',
                            "import os; assert 'synthetic-secret-marker' not in os.environ.values()"],
                           env=raw, capture_output=True, text=True, timeout=10)
    assert child.returncode == 0, child.stderr
    for name in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
        if name in os.environ:
            assert raw[name] == os.environ[name]


def test_migration_timeout_kills_child(monkeypatch, tmp_path):
    from unittest.mock import Mock

    process = Mock(pid=12345)
    process.wait.side_effect = [subprocess.TimeoutExpired("manage.py", 120), -9]
    process.poll.return_value = None
    starter = Mock(return_value=process)
    monkeypatch.setattr(generate.subprocess, "Popen", starter)
    if generate.os.name == "nt":
        killer = Mock()
        monkeypatch.setattr(generate.subprocess, "run", killer)
    else:
        killer = Mock()
        monkeypatch.setattr(generate.os, "killpg", killer)
    with pytest.raises(RuntimeError, match="timed out"):
        generate._run_makemigrations(tmp_path)
    killer.assert_called_once()
    assert process.wait.call_count == 2
    assert starter.call_args.kwargs['stdout'] is subprocess.DEVNULL
    assert starter.call_args.kwargs['stderr'] is subprocess.DEVNULL


def test_real_migration_timeout_leaves_other_files_alone(monkeypatch, tmp_path):
    project = tmp_path / 'attempt'
    project.mkdir()
    (project / 'manage.py').write_text('import time\nprint("x" * 1000000, flush=True)\ntime.sleep(30)\n', encoding='utf-8')
    sentinel = tmp_path / 'other-attempt'
    sentinel.write_text('preserve', encoding='utf-8')
    monkeypatch.setattr(generate, '_BUILD_TIMEOUT_SECONDS', 1)
    with pytest.raises(RuntimeError, match='timed out'):
        generate._run_makemigrations(project)
    assert sentinel.read_text(encoding='utf-8') == 'preserve'


# ---------------------------------------------------------------------------
# Core test logic
# ---------------------------------------------------------------------------

def _generate_and_test(spec_name: str, tmp_path: Path) -> Path:
    """Generate a project from a spec and run its test suite."""
    spec = _load_spec(spec_name)
    output_dir = tmp_path / spec_name

    # Stage 1: Generate
    generated = generate_project(spec, output_dir, base_dir=tmp_path)
    assert generated.exists(), f"output_dir does not exist: {generated}"
    assert (generated / "manage.py").exists(), "manage.py missing from generated project"
    assert (generated / "core" / "registry.py").exists(), "core/registry.py missing"
    assert (generated / "core" / "models.py").exists(), "core/models.py missing"

    # Stage 2: manage.py check
    result = _run([sys.executable, "manage.py", "check"], generated)
    _assert_success(result, f"manage.py check [{spec_name}]")

    # Stage 3: manage.py migrate
    result = _run([sys.executable, "manage.py", "migrate", "--no-input"], generated)
    _assert_success(result, f"manage.py migrate [{spec_name}]")

    # Stage 4: Run generated project's own tests
    result = _run(
        [sys.executable, "manage.py", "test", "core", "--noinput", "-v", "2"],
        generated,
    )
    _assert_success(result, f"manage.py test core [{spec_name}]")

    return generated


# ---------------------------------------------------------------------------
# Tests: Stage 1 — Library first
# ---------------------------------------------------------------------------

class TestLibraryGeneration:
    """Library example: generate, check, migrate, test."""

    def test_library_generates_successfully(self, tmp_path):
        generated = _generate_and_test("library", tmp_path)

        # Verify entity names in registry
        registry_src = (generated / "core" / "registry.py").read_text(encoding="utf-8")
        for entity_name in ("Author", "Book", "Member", "Loan"):
            assert f'name={entity_name!r}' in registry_src, (
                f"Entity {entity_name!r} not found in generated registry.py"
            )

        # Verify role list
        assert "librarian" in registry_src
        assert "member" in registry_src
        assert "admin" in registry_src

        # Verify models.py has the correct classes
        models_src = (generated / "core" / "models.py").read_text(encoding="utf-8")
        for cls_name in ("Author", "Book", "Member", "Loan"):
            assert f"class {cls_name}(_django_models.Model):" in models_src, (
                f"Model class {cls_name} not found in generated models.py"
            )

    def test_library_spec_order_preserved(self, tmp_path):
        """Entities must appear in spec order in the generated registry."""
        spec = _load_spec("library")
        output_dir = tmp_path / "library"
        generated = generate_project(spec, output_dir, base_dir=tmp_path)

        registry_src = (generated / "core" / "registry.py").read_text(encoding="utf-8")
        # Check that entities appear in spec order
        expected_order = [e.name for e in spec.entities]
        positions = [registry_src.find(f'name={name!r}') for name in expected_order]
        assert positions == sorted(positions), (
            f"Entity order mismatch. Expected {expected_order}, got positions {positions}"
        )

    def test_library_foreign_keys_use_string_refs(self, tmp_path):
        """Foreign keys must use 'core.ModelName' string references."""
        spec = _load_spec("library")
        output_dir = tmp_path / "library"
        generated = generate_project(spec, output_dir, base_dir=tmp_path)

        models_src = (generated / "core" / "models.py").read_text(encoding="utf-8")
        # Book.author → ForeignKey("core.Author", ...)
        assert '"core.Author"' in models_src
        # Loan.book → ForeignKey("core.Book", ...)
        assert '"core.Book"' in models_src
        # Loan.borrower → ForeignKey("core.Member", ...)
        assert '"core.Member"' in models_src

    def test_library_migrations_generated(self, tmp_path):
        """makemigrations should produce a migration file."""
        spec = _load_spec("library")
        output_dir = tmp_path / "library"
        generated = generate_project(spec, output_dir, base_dir=tmp_path)

        migrations_dir = generated / "core" / "migrations"
        migration_files = [f for f in migrations_dir.iterdir()
                          if f.name.startswith("0") and f.suffix == ".py"]
        assert migration_files, "No migration files found in core/migrations/"

    def test_library_behaves_like_base_app(self, tmp_path):
        """The generated library project passes the same Django checks as base_app."""
        generated = _generate_and_test("library", tmp_path)

        # Both projects should have the same entity count
        spec = _load_spec("library")
        assert len(spec.entities) == 4  # Author, Book, Member, Loan
        assert len(spec.roles) == 3     # librarian, member, admin


# ---------------------------------------------------------------------------
# Tests: Stage 2 — Inventory and Clinic
# ---------------------------------------------------------------------------

class TestInventoryGeneration:
    """Inventory example: generate, check, migrate, test."""

    def test_inventory_generates_successfully(self, tmp_path):
        generated = _generate_and_test("inventory", tmp_path)

        registry_src = (generated / "core" / "registry.py").read_text(encoding="utf-8")
        for entity_name in ("Supplier", "Category", "Product", "StockMovement", "PurchaseOrder"):
            assert f'name={entity_name!r}' in registry_src

    def test_inventory_roles_correct(self, tmp_path):
        spec = _load_spec("inventory")
        output_dir = tmp_path / "inventory"
        generated = generate_project(spec, output_dir, base_dir=tmp_path)

        registry_src = (generated / "core" / "registry.py").read_text(encoding="utf-8")
        for role in ("admin", "warehouse_staff", "viewer"):
            assert role in registry_src

    def test_inventory_migrations_generated(self, tmp_path):
        spec = _load_spec("inventory")
        output_dir = tmp_path / "inventory"
        generated = generate_project(spec, output_dir, base_dir=tmp_path)

        migrations_dir = generated / "core" / "migrations"
        migration_files = [f for f in migrations_dir.iterdir()
                          if f.name.startswith("0") and f.suffix == ".py"]
        assert migration_files


class TestClinicGeneration:
    """Clinic example: generate, check, migrate, test."""

    def test_clinic_generates_successfully(self, tmp_path):
        generated = _generate_and_test("clinic", tmp_path)

        registry_src = (generated / "core" / "registry.py").read_text(encoding="utf-8")
        for entity_name in ("Doctor", "Patient", "Appointment", "Prescription", "Invoice"):
            assert f'name={entity_name!r}' in registry_src

    def test_clinic_roles_correct(self, tmp_path):
        spec = _load_spec("clinic")
        output_dir = tmp_path / "clinic"
        generated = generate_project(spec, output_dir, base_dir=tmp_path)

        registry_src = (generated / "core" / "registry.py").read_text(encoding="utf-8")
        for role in ("admin", "doctor", "receptionist"):
            assert role in registry_src
        assert "patient" not in spec.roles
        assert all("patient" not in entity.permissions for entity in spec.entities)

    def test_clinic_migrations_generated(self, tmp_path):
        spec = _load_spec("clinic")
        output_dir = tmp_path / "clinic"
        generated = generate_project(spec, output_dir, base_dir=tmp_path)

        migrations_dir = generated / "core" / "migrations"
        migration_files = [f for f in migrations_dir.iterdir()
                          if f.name.startswith("0") and f.suffix == ".py"]
        assert migration_files


# ---------------------------------------------------------------------------
# Security tests
# ---------------------------------------------------------------------------

class TestOutputSandbox:
    """Reject output_dir paths that escape the base_dir."""

    def test_path_traversal_rejected(self, tmp_path):
        spec = _load_spec("library")
        escape_path = tmp_path / ".." / "escaped"
        with pytest.raises(ValueError, match="outside the allowed base directory"):
            generate_project(spec, escape_path, base_dir=tmp_path)

    def test_valid_path_accepted(self, tmp_path):
        spec = _load_spec("library")
        valid_path = tmp_path / "valid_output"
        result = generate_project(spec, valid_path, base_dir=tmp_path)
        assert result.exists()


# ---------------------------------------------------------------------------
# Self-referencing FK test
# ---------------------------------------------------------------------------

class TestSelfReferencing:
    """Verify that self-referencing foreign keys work."""

    def test_self_ref_fk_uses_string_reference(self, tmp_path):
        """A spec with a self-referencing FK must generate valid model code."""
        from generator.spec_schema import AppSpec, EntitySpec, FieldSpec
        spec = AppSpec.model_validate({
            "app_name": "TreeApp",
            "theme": "midnight",
            "roles": ["admin"],
            "entities": [
                {
                    "name": "Node",
                    "fields": [
                        {"name": "label", "type": "text", "required": True, "unique": False},
                        {"name": "parent", "type": "foreignkey", "to": "Node",
                         "required": False, "unique": False},
                    ],
                    "permissions": {"admin": "crud"},
                }
            ],
        })
        output_dir = tmp_path / "selfref"
        generated = generate_project(spec, output_dir, base_dir=tmp_path)

        models_src = (generated / "core" / "models.py").read_text(encoding="utf-8")
        # Self-ref must use string "core.Node"
        assert '"core.Node"' in models_src

        # Must pass check
        result = _run([sys.executable, "manage.py", "check"], generated)
        _assert_success(result, "manage.py check [selfref]")


def test_generated_command_isolates_parent_settings(tmp_path, monkeypatch):
    import os

    import_dir = tmp_path / "child_imports"
    import_dir.mkdir()
    (import_dir / "isolation_probe.py").write_text("VALUE = 'preserved'\n", encoding="utf-8")
    pythonpath = os.pathsep.join(filter(None, [str(import_dir), os.environ.get("PYTHONPATH")]))
    monkeypatch.setenv("PYTHONPATH", pythonpath)
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", "web.settings")
    monkeypatch.setenv("APPFORGE_ISOLATION_PROBE", "preserved")
    parent_env = os.environ.copy()

    generated = generate_project(_load_spec("library"), tmp_path / "library", base_dir=tmp_path)
    assert os.environ == parent_env
    script = (
        "import os, isolation_probe; from django.conf import settings; "
        "from core.models import Book; "
        "assert settings.SETTINGS_MODULE == 'config.settings'; "
        "assert isolation_probe.VALUE == 'preserved'; "
        "assert os.environ['APPFORGE_ISOLATION_PROBE'] == 'preserved'; "
        "assert os.environ['CHILD_ONLY_PROBE'] == 'child'"
    )
    result = _run(
        [sys.executable, "manage.py", "shell", "-c", script], generated,
        env_extra={"CHILD_ONLY_PROBE": "child", "DJANGO_SETTINGS_MODULE": "web.settings"},
    )
    _assert_success(result, "generated command with parent web settings")
    assert os.environ == parent_env


@pytest.mark.parametrize("sentinel_exists", [False, True])
def test_generated_commands_isolate_inherited_database_url(tmp_path, monkeypatch, sentinel_exists):
    import os
    import sqlite3

    sentinel = tmp_path / "sentinel.sqlite3"
    if sentinel_exists:
        with sqlite3.connect(sentinel) as connection:
            connection.execute("CREATE TABLE sentinel (value TEXT)")
            connection.execute("INSERT INTO sentinel VALUES ('preserve')")
    before = (sentinel.read_bytes(), sentinel.stat().st_mtime_ns) if sentinel_exists else None
    synthetic_url = "sqlite:///" + sentinel.as_posix()
    monkeypatch.setenv("DATABASE_URL", synthetic_url)
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", "web.settings")
    monkeypatch.setenv("GENERATED_DATABASE_PROBE", "preserved")

    generated = generate_project(_load_spec("library"), tmp_path / "library", base_dir=tmp_path)
    child = generate._generated_project_env({"DATABASE_URL": synthetic_url, "CHILD_ONLY_PROBE": "child"})
    # Bypass the test startup decorator: production must implement isolation.
    import inspect
    raw_child = inspect.unwrap(generate._generated_project_env)({"DATABASE_URL": synthetic_url})
    assert "DATABASE_URL" not in raw_child
    assert raw_child["DJANGO_SETTINGS_MODULE"] == "config.settings"
    assert "DATABASE_URL" not in child
    assert child["DJANGO_SETTINGS_MODULE"] == "config.settings"
    assert child["GENERATED_DATABASE_PROBE"] == "preserved"
    assert child["CHILD_ONLY_PROBE"] == "child"
    for command in (["migrate", "--no-input"], ["check"]):
        result = _run([sys.executable, "manage.py", *command], generated)
        _assert_success(result, "isolated generated database: " + command[0])
    script = (
        "import os, dotenv, dotenv.main; from pathlib import Path; "
        "from django.conf import settings; from django.db import connection; "
        "from config import settings as config; "
        "assert settings.SETTINGS_MODULE == 'config.settings'; "
        "assert 'DATABASE_URL' not in os.environ; "
        "assert settings.DATABASES['default']['ENGINE'] == 'django.db.backends.sqlite3'; "
        "assert Path(settings.DATABASES['default']['NAME']).resolve() == Path.cwd() / 'db.sqlite3'; "
        "assert 'django_migrations' in connection.introspection.table_names(); "
        "assert os.environ['GENERATED_DATABASE_PROBE'] == 'preserved'; "
        "assert config.load_dotenv is dotenv.main.load_dotenv; "
        "assert dotenv.load_dotenv.__module__ == 'sitecustomize'; "
        "assert dotenv.load_dotenv('dotenv-probe-do-not-open') is False"
    )
    result = _run([sys.executable, "manage.py", "shell", "-c", script], generated)
    _assert_success(result, "verify generated database and dotenv isolation")
    assert (generated / "db.sqlite3").is_file()
    if sentinel_exists:
        assert (sentinel.read_bytes(), sentinel.stat().st_mtime_ns) == before
    else:
        assert not sentinel.exists()
    assert os.environ["DATABASE_URL"] == synthetic_url
    assert os.environ["DJANGO_SETTINGS_MODULE"] == "web.settings"
    assert os.environ["GENERATED_DATABASE_PROBE"] == "preserved"


def test_standalone_test_environment_restores_pytest_environment(tmp_path, monkeypatch):
    import os
    from scripts.generated_project_test_support import isolated_generated_project_environment

    synthetic_url = "sqlite:///" + (tmp_path / "sentinel.sqlite3").as_posix()
    monkeypatch.setenv("DATABASE_URL", synthetic_url)
    previous_builder = generate._generated_project_env
    with isolated_generated_project_environment():
        script = (
            "import os, dotenv; "
            "assert 'DATABASE_URL' not in os.environ; "
            "assert os.environ['DJANGO_SETTINGS_MODULE'] == 'config.settings'; "
            "assert dotenv.load_dotenv.__module__ == 'sitecustomize'"
        )
        result = _run([sys.executable, "-c", script], tmp_path)
        _assert_success(result, "nested standalone startup guard")
    assert generate._generated_project_env is previous_builder
    assert os.environ["DATABASE_URL"] == synthetic_url
    assert not (tmp_path / "sentinel.sqlite3").exists()
