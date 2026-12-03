import copy
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from generator.engine import auto_repair, load_blueprints
from generator import generate
from generator.generate import generate_project
from generator.spec_schema import AppSpec, EntitySpec, FieldSpec
from generator.package import make_zip


def minimal_spec():
    return {"app_name": "RegressionApp", "theme": "midnight", "roles": ["admin", "viewer"],
            "entities": [{"name": "RecordEntry", "fields": [{"name": "title", "type": "text"}],
                          "permissions": {"admin": "crud"}}]}


@pytest.mark.parametrize("key", ["roles", "entities"])
def test_missing_required_collections_rejected(key):
    data = minimal_spec()
    del data[key]
    with pytest.raises(ValidationError):
        AppSpec.model_validate(data)


def test_missing_entity_fields_rejected():
    with pytest.raises(ValidationError):
        EntitySpec(name="Entry")


def test_fields_cannot_shadow_remaining_django_model_methods():
    for name in ("save_base", "asave", "adelete", "arefresh_from_db", "validate_constraints", "get_constraints", "date_error_message"):
        with pytest.raises(ValidationError, match="Django reserved word"):
            FieldSpec(name=name, type="text")


@pytest.mark.parametrize("field", [
    {"name": "status", "type": "choice", "options": ["A"], "to": "Entry"},
    {"name": "parent", "type": "foreignkey", "to": "Entry", "options": ["A"]},
])
def test_wrong_type_extras_rejected(field):
    with pytest.raises(ValidationError):
        FieldSpec.model_validate(field)


def test_repair_preserves_permissions_and_optional_fields():
    data = minimal_spec()
    before = copy.deepcopy(data)
    repaired = auto_repair(data)
    assert repaired == before
    assert data == before


def test_generation_rejects_base_directory_without_deleting_it(tmp_path):
    marker = tmp_path / "keep.txt"
    marker.write_text("keep")
    with pytest.raises(ValueError, match="child"):
        generate_project(AppSpec.model_validate(minimal_spec()), tmp_path, base_dir=tmp_path)
    assert marker.read_text() == "keep"


def test_generation_revalidates_mutated_spec_before_deletion(tmp_path):
    spec = AppSpec.model_validate(minimal_spec())
    spec.entities[0].name = "Injected;Code"
    output = tmp_path / "output"
    output.mkdir()
    marker = output / "keep.txt"
    marker.write_text("keep")
    with pytest.raises(ValidationError):
        generate_project(spec, output, base_dir=tmp_path)
    assert marker.exists()


def test_blueprint_filename_must_match_id(tmp_path):
    (tmp_path / "wrong.json").write_text(json.dumps({"id": "correct", "aliases": [], "spec": minimal_spec()}))
    assert load_blueprints(tmp_path) == {}


def test_all_unique_field_types_generate_and_enforce_constraints(tmp_path):
    data = minimal_spec()
    data["entities"][0]["fields"] = [
        {"name": "title", "type": "integer", "required": True, "unique": True},
        {"name": "notes", "type": "longtext", "unique": True},
        {"name": "enabled", "type": "boolean", "unique": True},
        {"name": "day", "type": "date", "required": True, "unique": True},
        {"name": "moment", "type": "datetime", "required": True, "unique": True},
        {"name": "code", "type": "text", "unique": True},
        {"name": "kind", "type": "choice", "options": ["A", "B"], "unique": True},
        {"name": "parent", "type": "foreignkey", "to": "RecordEntry", "unique": True},
    ]
    output = generate_project(AppSpec.model_validate(data), tmp_path / "unique", base_dir=tmp_path)
    script = '''
from core.models import RecordEntry
from core.forms import FORM_REGISTRY
for name in ['title', 'notes', 'enabled', 'day', 'moment', 'code', 'kind', 'parent']:
    assert RecordEntry._meta.get_field(name).unique, name
assert str(RecordEntry(title=42)) == '42'
assert not FORM_REGISTRY['RecordEntry']().fields['enabled'].required
assert RecordEntry._meta.get_field('code').null
assert RecordEntry._meta.get_field('kind').null
'''
    result = subprocess.run([sys.executable, "manage.py", "shell", "-c", script], cwd=output, capture_output=True, text=True, env=generate._generated_project_env())
    assert result.returncode == 0, result.stderr


def test_zip_excludes_environment_backups_and_repository_files(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    for filename in [".env", ".env.production", ".env.backup", ".env.example", "manage.py"]:
        (project / filename).write_text("sample")
    (project / ".git").mkdir()
    (project / ".git" / "config").write_text("private")
    output = make_zip(project, tmp_path / "app.zip")
    with zipfile.ZipFile(output) as archive:
        assert set(archive.namelist()) == {"project/.env.example", "project/manage.py"}


def test_zip_rejects_missing_source(tmp_path):
    with pytest.raises(ValueError, match="existing directory"):
        make_zip(tmp_path / "missing", tmp_path / "app.zip")


def test_production_settings_require_real_secret():
    env = generate._generated_project_env()
    # This tests the packaged application's production settings directly;
    # generated build children deliberately do not inherit these values.
    env.update({"DEBUG": "False", "SECRET_KEY": "insecure-dev-key-change-me"})
    template = Path(__file__).resolve().parents[1] / "templates_src" / "config" / "settings.py"
    result = subprocess.run([sys.executable, str(template)], env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "Set a unique SECRET_KEY" in result.stderr


@pytest.mark.parametrize("reverse_fields", [False, True])
def test_models_field_does_not_shadow_django_import(tmp_path, reverse_fields):
    data = minimal_spec()
    fields = [{"name": "models", "type": "text"}, {"name": "title", "type": "text"}]
    data["entities"][0]["fields"] = fields[::-1] if reverse_fields else fields
    output = generate_project(AppSpec.model_validate(data), tmp_path / "app", base_dir=tmp_path)
    for args in (["check"], ["migrate", "--noinput"]):
        result = subprocess.run([sys.executable, "manage.py", *args], cwd=output,
                                env=generate._generated_project_env(), capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    script = (
        "from core.models import RecordEntry; from django.urls import resolve, reverse; "
        "RecordEntry.objects.create(models='safe', title='Working'); "
        "assert RecordEntry.objects.get().models == 'safe'; "
        "assert resolve(reverse('recordentry_list')).view_name == 'recordentry_list'; "
        "assert resolve(reverse('recordentry_create')).view_name == 'recordentry_create'"
    )
    result = subprocess.run([sys.executable, "manage.py", "shell", "-c", script], cwd=output,
                            env=generate._generated_project_env(), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_admin_entity_rejected_before_rendering(tmp_path):
    data = minimal_spec(); data["entities"][0]["name"] = "Admin"
    with pytest.raises(ValidationError, match="reserved Django admin URL"):
        AppSpec.model_validate(data)
    # A caller mutating an already validated object is rejected as well.
    spec = AppSpec.model_validate(minimal_spec()); spec.entities[0].name = "Admin"
    with pytest.raises(ValidationError, match="reserved Django admin URL"):
        generate_project(spec, tmp_path / "app", base_dir=tmp_path)
    assert not (tmp_path / "app").exists()


def test_generated_subprocess_error_does_not_expose_output(tmp_path, monkeypatch):
    from unittest.mock import Mock
    marker = "SYNTHETIC_INTERNAL_MARKER"
    child = Mock(stdout=marker, stderr=marker)
    child.wait.return_value = 1
    monkeypatch.setattr(generate.subprocess, "Popen", Mock(return_value=child))
    with pytest.raises(RuntimeError) as error:
        generate._run_makemigrations(tmp_path)
    assert "makemigrations failed" in str(error.value)
    assert marker not in str(error.value)
