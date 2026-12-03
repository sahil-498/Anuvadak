"""Canonical projections and generated Django metadata must agree."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from generator import generate
from generator.db_design import DesignError, describe_design
from generator.spec_schema import AppSpec

ROOT = Path(__file__).resolve().parent.parent


def test_diagram_layers_lines_beneath_cards_and_labels_above():
    template = (ROOT / "web/templates/web/database_design.html").read_text(encoding="utf-8")
    assert template.index('class="design-edge"') < template.index('class="design-node"') < template.index('class="design-edge-label"')


def load_example(name):
    return json.loads((ROOT / "examples" / f"{name}.json").read_text(encoding="utf-8"))


def test_relationships_and_storage_match_declared_semantics():
    design = describe_design(load_example("database_relationships"))
    relationships = {(r["source"], r["field"]): r for r in design["relationships"]}
    assert (relationships[("core_book", "author")]["source_to_target"],
            relationships[("core_book", "author")]["target_to_source"]) == ("1", "0..many")
    assert relationships[("core_book", "editor")]["source_to_target"] == "0..1"
    assert relationships[("core_profile", "person")]["target_to_source"] == "0..1"
    assert relationships[("core_category", "parent")]["target"] == "core_category"
    assert relationships[("core_category", "alternate_parent")]["source_to_target"] == "0..1"
    assert relationships[("core_category", "alternate_parent")]["target_to_source"] == "0..1"
    assert {relationships[("core_enrollment", name)]["target"] for name in ("student", "course")} == {
        "core_student", "core_course"}
    tables = {table["name"]: table for table in design["tables"]}
    columns = {column["name"]: column for column in tables["core_book"]["columns"]}
    assert columns["author_id"]["target"] == "core_author.id" and not columns["author_id"]["nullable"]
    assert columns["editor_id"]["nullable"]
    assert not next(c for c in tables["core_enrollment"]["columns"] if c["name"] == "grade")["nullable"]
    assert any("does not prove normalization" in warning for warning in design["warnings"])


def test_small_diagram_does_not_reserve_large_empty_grid():
    design = describe_design({"app_name": "Simple", "theme": "forest", "roles": ["staff"],
                              "entities": [{"name": "Book", "fields": [{"name": "title", "type": "text"}],
                                            "permissions": {"staff": "r"}}]})
    assert design["width"] == 540 and design["height"] == 210


def test_self_relationship_label_fits_diagram_canvas():
    design = describe_design({"app_name": "Simple", "theme": "forest", "roles": ["staff"],
        "entities": [{"name": "Category", "fields": [
            {"name": "parent", "type": "foreignkey", "to": "Category"}],
            "permissions": {"staff": "r"}}]})
    relationship = design["relationships"][0]
    assert relationship["source"] == relationship["target"]
    assert relationship["label_x"] + 140 <= design["width"]


def test_invalid_relationships_and_reserved_columns_are_rejected():
    data = load_example("database_relationships")
    data["entities"][1]["fields"][1]["to"] = "Missing"
    with pytest.raises(ValidationError):
        describe_design(data)
    data = load_example("database_relationships")
    data["entities"][0]["name"] = '<script>alert("x")</script>'
    with pytest.raises(ValidationError):
        describe_design(data)


def test_generated_table_and_column_collision_guards(monkeypatch):
    from generator import db_design
    raw = load_example("database_relationships")
    with monkeypatch.context() as patch:
        patch.setattr(db_design, "core_table_name", lambda name: "core_same")
        with pytest.raises(DesignError, match="table names collide"):
            describe_design(raw)
    with monkeypatch.context() as patch:
        patch.setattr(db_design, "foreign_key_column", lambda name: "title")
        with pytest.raises(DesignError, match="columns collide"):
            describe_design(raw)
    data = load_example("leave_approvals")
    data["entities"][0]["fields"].append({"name": "appforge_owner", "type": "text"})
    with pytest.raises(ValidationError):
        describe_design(data)
    for name in ("appforge_revision", "appforge_started"):
        data = load_example("leave_approvals")
        data["entities"][0]["fields"].append({"name": name, "type": "integer"})
        with pytest.raises(ValidationError):
            describe_design(data)
    data = load_example("leave_approvals")
    data["entities"].append({"name": "AppforgeTransitionAudit", "fields": [{"name": "note", "type": "text"}],
                             "permissions": {"manager": "r"}})
    with pytest.raises(ValidationError):
        describe_design(data)


def test_generator_blocks_failed_design_before_touching_output(tmp_path, monkeypatch):
    spec = AppSpec.model_validate(load_example("database_relationships"))
    output = tmp_path / "project"
    output.mkdir()
    marker = output / "existing.txt"
    marker.write_text("preserve", encoding="utf-8")
    def reject(_spec):
        raise DesignError("Generated database table names collide.")
    monkeypatch.setattr(generate, "describe_design", reject)
    with pytest.raises(DesignError, match="table names collide"):
        generate.generate_project(spec, output, base_dir=tmp_path)
    assert marker.read_text(encoding="utf-8") == "preserve"


def test_dense_design_layout_is_bounded_and_relationships_remain_distinct():
    entities = []
    for i in range(15):
        fields = [{"name": "amount", "type": "integer"}]
        fields.extend({"name": f"ref_{j}", "type": "foreignkey", "to": f"Entity{(i + j) % 15}"}
                      for j in range(19))
        calculations = [{"name": f"calc_{j}", "expression": {"op": "field", "field": "amount"}}
                        for j in range(10)]
        entities.append({"name": f"Entity{i}", "fields": fields, "calculations": calculations,
                         "permissions": {"staff": "r"}})
    design = describe_design({"app_name": "LargeDesign", "theme": "forest", "roles": ["staff"], "entities": entities})
    assert len(design["tables"]) == 15 and len(design["relationships"]) == 285 and design["dense"]
    assert [rel["number"] for rel in design["relationships"]] == list(range(1, 286))
    assert all(table["height"] < 760 and table["y"] + table["height"] <= design["height"]
               for table in design["tables"])
    assert all(table["x"] + 320 <= design["width"] for table in design["tables"])


def test_design_filter_uses_dom_attributes_without_html_insertion():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js unavailable for offline client behavior checks")
    result = subprocess.run([node, str(ROOT / "tests/design_filter_checks.js"),
                             str(ROOT / "web/static/web/js/design.js")], text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("name", ["database_relationships", "leave_approvals", "sales_inventory"])
def test_projection_matches_generated_model_metadata_and_migrations(tmp_path, name):
    raw = load_example(name)
    if name == "database_relationships":
        raw["entities"][-1]["fields"].extend([
            {"name": "optional_unique_text", "type": "text", "unique": True},
            {"name": "optional_unique_longtext", "type": "longtext", "unique": True},
            {"name": "optional_unique_choice", "type": "choice", "unique": True, "options": ["one"]},
            {"name": "optional_number", "type": "integer"},
            {"name": "optional_amount", "type": "decimal"},
            {"name": "optional_flag", "type": "boolean"},
            {"name": "required_flag", "type": "boolean", "required": True},
            {"name": "optional_timestamp", "type": "datetime"},
        ])
    spec = AppSpec.model_validate(raw)
    design = describe_design(spec)
    project = generate.generate_project(spec, tmp_path / name, base_dir=tmp_path)
    env = generate._generated_project_env()
    for command in (["check"], ["migrate", "--noinput"]):
        result = subprocess.run([sys.executable, "manage.py", *command], cwd=project,
                                env=env, text=True, capture_output=True)
        assert result.returncode == 0, result.stdout + result.stderr
    script = '''
import json
from django.apps import apps
models = list(apps.get_app_config("core").get_models())
models.append(apps.get_model("auth", "User"))
result = {}
for model in models:
    fields = {}
    for field in model._meta.concrete_fields:
        remote = field.remote_field.model if field.is_relation else None
        fields[field.column] = {"logical_type": field.get_internal_type(), "nullable": field.null, "blank": field.blank,
            "unique": field.unique, "primary": field.primary_key,
            "target": remote._meta.db_table + "." + field.target_field.column if remote else None}
    result[model._meta.db_table] = fields
print(json.dumps(result))
'''
    result = subprocess.run([sys.executable, "manage.py", "shell", "-c", script], cwd=project,
                            env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    actual = json.loads(result.stdout[result.stdout.index("{"):])
    for table in design["tables"]:
        assert table["name"] in actual
        metadata = actual[table["name"]]
        if table["kind"] != "Framework table (partial)":
            assert set(metadata) == {column["name"] for column in table["columns"]}
        for column in table["columns"]:
            expected_type = column["logical_type"].split("(")[0]
            expected = {"logical_type": expected_type, "nullable": column["nullable"],
                        "unique": column["unique"], "primary": column["primary"], "target": column["target"]}
            assert {key: value for key, value in metadata[column["name"]].items() if key != "blank"} == expected
            if column["name"] == "required_flag":
                assert column["required"] and metadata[column["name"]]["blank"]
                assert "accepts blank" in column["note"]
        assert not set(table["computed"]) & set(metadata)
    if name == "database_relationships":
        result = subprocess.run([sys.executable, "manage.py", "test", "core", "--noinput"],
                                cwd=project, env=env, text=True, capture_output=True)
        assert result.returncode == 0, result.stdout + result.stderr
        count = re.search(r"Ran (\d+) tests?", result.stderr)
        assert count, result.stderr
        print(f"junction generated project: {count.group(1)} Django tests passed")
