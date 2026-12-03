"""
tests/test_engine.py
--------------------
Tests for generator/engine.py:
- Every patch op works
- Invalid ops are ignored
- Input spec is never mutated (deep copy)
- The 20-op cap
- remove_entity cleans foreign keys pointing to it
- auto_repair cases (missing FK targets, unknown roles, empty/partial permissions)
- summarize format (one line per entity, Roles line, no JSON)
- uncovered with plurals and PascalCase
- load_blueprints skips invalid files and candidates/ subfolder
- TfidfFallback returns 'gym' for 'gym with trainers and members'
"""

from __future__ import annotations

import copy
import json
import pathlib
import pytest

from generator.engine import (
    load_blueprints,
    apply_patch,
    auto_repair,
    summarize,
    uncovered,
    TfidfFallback,
)
from generator.spec_schema import BlueprintWrapper


# ---------------------------------------------------------------------------
# Fixtures / sample specs
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_spec() -> dict:
    return {
        "app_name": "TaskTracker",
        "theme": "midnight",
        "roles": ["admin", "member"],
        "entities": [
            {
                "name": "Project",
                "fields": [
                    {"name": "title", "type": "text", "required": True, "unique": False},
                    {"name": "is_active", "type": "boolean", "required": False, "unique": False},
                ],
                "permissions": {"admin": "crud", "member": "r"},
            },
            {
                "name": "Task",
                "fields": [
                    {"name": "name", "type": "text", "required": True, "unique": False},
                    {"name": "project", "type": "foreignkey", "to": "Project", "required": True, "unique": False},
                ],
                "permissions": {"admin": "crud", "member": "cru"},
            },
        ],
    }


# ---------------------------------------------------------------------------
# 1. Every op works
# ---------------------------------------------------------------------------

def test_apply_patch_every_op_works(sample_spec):
    ops = [
        {"op": "rename_app", "new_name": "TaskManager"},
        {"op": "add_role", "role": "manager"},
        {
            "op": "add_entity",
            "entity": {
                "name": "Comment",
                "fields": [
                    {"name": "body", "type": "string", "required": True},  # string should normalize to text
                ],
                "permissions": {"admin": "crud", "member": "r"},
            },
        },
        {"op": "remove_entity", "entity": "Task"},
        {"op": "add_field", "entity": "Project", "field": {"name": "code", "type": "CharField", "required": False}},
        {"op": "remove_field", "entity": "Project", "field": "is_active"},
    ]

    res = apply_patch(sample_spec, ops)

    # rename_app
    assert res["app_name"] == "TaskManager"
    # add_role
    assert "manager" in res["roles"]
    # add_entity (normalized)
    entity_names = [e["name"] for e in res["entities"]]
    assert "Comment" in entity_names
    comment_ent = next(e for e in res["entities"] if e["name"] == "Comment")
    assert comment_ent["fields"][0]["type"] == "text"  # normalized from string
    # remove_entity
    assert "Task" not in entity_names
    # add_field (normalized) & remove_field
    proj_ent = next(e for e in res["entities"] if e["name"] == "Project")
    field_names = [f["name"] for f in proj_ent["fields"]]
    assert "code" in field_names
    assert "is_active" not in field_names
    code_field = next(f for f in proj_ent["fields"] if f["name"] == "code")
    assert code_field["type"] == "text"  # normalized from CharField


# ---------------------------------------------------------------------------
# 2. Invalid ops are ignored
# ---------------------------------------------------------------------------

def test_apply_patch_invalid_ops_ignored(sample_spec):
    orig_copy = copy.deepcopy(sample_spec)

    invalid_ops = [
        {"op": "unknown_action", "param": "val"},
        {"op": "rename_app"},  # missing new_name
        {"op": "add_role"},  # missing role
        {"op": "add_entity"},  # missing entity
        {"op": "remove_entity"},  # missing entity name
        {"op": "add_field", "entity": "Project"},  # missing field
        {"op": "remove_field", "entity": "Project"},  # missing field
        {"op": "add_field", "entity": "NonExistent", "field": {"name": "x", "type": "text"}},  # unknown entity
        {"op": "remove_field", "entity": "NonExistent", "field": "x"},  # unknown entity
        {"op": "remove_entity", "entity": "NonExistent"},  # unknown entity
        {"op": "add_role", "role": "admin"},  # already present
        {"op": "add_entity", "entity": {"name": "project", "fields": []}},  # already exists (case-insensitive)
        {"op": "add_field", "entity": "Project", "field": {"name": "title", "type": "text"}},  # already exists
        None,  # not a dict
        "invalid_op_string",  # not a dict
        12345,  # not a dict
    ]

    res = apply_patch(sample_spec, invalid_ops)
    assert res == orig_copy


def test_apply_patch_role_maximum(sample_spec):
    spec = copy.deepcopy(sample_spec)
    spec["roles"] = ["r1", "r2", "r3", "r4", "r5", "r6"]
    res = apply_patch(spec, [{"op": "add_role", "role": "r7"}])
    assert len(res["roles"]) == 6
    assert "r7" not in res["roles"]


# ---------------------------------------------------------------------------
# 3. Input is not mutated
# ---------------------------------------------------------------------------

def test_input_is_never_mutated(sample_spec):
    orig_copy = copy.deepcopy(sample_spec)

    patch_ops = [{"op": "rename_app", "new_name": "MutatedApp"}, {"op": "add_role", "role": "tester"}]
    res_patch = apply_patch(sample_spec, patch_ops)
    assert sample_spec == orig_copy
    assert res_patch is not sample_spec

    res_repair = auto_repair(sample_spec)
    assert sample_spec == orig_copy
    assert res_repair is not sample_spec


# ---------------------------------------------------------------------------
# 4. The 20-op cap
# ---------------------------------------------------------------------------

def test_apply_patch_twenty_op_cap(sample_spec):
    ops = [{"op": "rename_app", "new_name": f"App{i}"} for i in range(1, 26)]
    res = apply_patch(sample_spec, ops)
    # The 20th op is App20, ops 21-25 must be ignored
    assert res["app_name"] == "App20"


# ---------------------------------------------------------------------------
# 5. remove_entity cleans foreignkeys
# ---------------------------------------------------------------------------

def test_remove_entity_cleans_foreignkeys(sample_spec):
    res = apply_patch(sample_spec, [{"op": "remove_entity", "entity": "Project"}])
    assert not any(e["name"] == "Project" for e in res["entities"])
    task_ent = next(e for e in res["entities"] if e["name"] == "Task")
    # The foreign key pointing to Project must be dropped
    fk_fields = [f for f in task_ent["fields"] if f.get("type") == "foreignkey" and f.get("to") == "Project"]
    assert len(fk_fields) == 0


# ---------------------------------------------------------------------------
# 6. auto_repair cases
# ---------------------------------------------------------------------------

def test_auto_repair_cases():
    spec = {
        "app_name": "Hospital",
        "theme": "forest",
        "roles": ["doctor", "nurse"],
        "entities": [
            {
                "name": "Patient",
                "fields": [
                    {"name": "name", "type": "text", "required": True},
                    {"name": "doctor", "type": "foreignkey", "to": "Doctor", "required": False},  # Doctor missing!
                ],
                "permissions": {
                    "doctor": "crud",
                    "nurse": "r",
                    "ghost_role": "cru",  # ghost_role not in roles!
                },
            },
            {
                "name": "Ward",
                "fields": [
                    {"name": "number", "type": "integer", "required": True},
                ],
                "permissions": {},  # empty permissions!
            },
            {
                "name": "Medication",
                "fields": [
                    {"name": "code", "type": "text", "required": True},
                ],
                "permissions": {"doctor": "crud"},  # partial permissions (missing nurse)!
            },
        ],
    }

    repaired = auto_repair(spec)

    # Theme must be preserved
    assert repaired["theme"] == "forest"

    # 1. Foreign key pointing to non-existent Doctor is dropped
    patient = next(e for e in repaired["entities"] if e["name"] == "Patient")
    fk_fields = [f for f in patient["fields"] if f.get("type") == "foreignkey"]
    assert len(fk_fields) == 0

    # 2. Permission for unknown role is dropped
    assert "ghost_role" not in patient["permissions"]
    assert patient["permissions"]["doctor"] == "crud"
    assert patient["permissions"]["nurse"] == "r"

    # 3. Empty permissions remain deny-by-default
    ward = next(e for e in repaired["entities"] if e["name"] == "Ward")
    assert ward["permissions"] == {}

    # 4. Partial permissions do not grant access to missing roles
    med = next(e for e in repaired["entities"] if e["name"] == "Medication")
    assert med["permissions"]["doctor"] == "crud"
    assert "nurse" not in med["permissions"]


# ---------------------------------------------------------------------------
# 7. summarize format
# ---------------------------------------------------------------------------

def test_summarize_format():
    spec = {
        "app_name": "LibraryApp",
        "roles": ["librarian", "member"],
        "entities": [
            {
                "name": "Book",
                "fields": [
                    {"name": "title", "type": "text"},
                    {"name": "pages", "type": "integer"},
                ],
            },
            {
                "name": "Author",
                "fields": [
                    {"name": "name", "type": "text"},
                ],
            },
        ],
    }

    summary = summarize(spec)
    expected_lines = [
        "Book: title:text, pages:integer",
        "Author: name:text",
        "Roles: librarian, member",
    ]
    assert summary == "\n".join(expected_lines)
    assert "{" not in summary
    assert "}" not in summary


# ---------------------------------------------------------------------------
# 8. uncovered with plurals and PascalCase
# ---------------------------------------------------------------------------

def test_uncovered_with_plurals_and_pascal_case():
    spec = {
        "app_name": "BlogApp",
        "roles": ["editor", "reader"],
        "entities": [
            {
                "name": "BlogPost",
                "fields": [
                    {"name": "title", "type": "text"},
                    {"name": "published_at", "type": "datetime"},
                ],
            },
            {
                "name": "ClassSession",
                "fields": [
                    {"name": "session_code", "type": "text"},
                ],
            },
        ],
    }

    terms = [
        "BlogPosts",       # plural, PascalCase -> matches BlogPost
        "published at",    # plain words -> matches published_at
        "readers",         # plural -> matches role reader
        "classes",         # trailing 'es' -> matches ClassSession word 'class'
        "editors",         # plural -> matches role editor
        "Newsletter",      # not in blueprint
        "subscription",    # not in blueprint
    ]

    uncov = uncovered(terms, spec)
    assert uncov == ["Newsletter", "subscription"]


# ---------------------------------------------------------------------------
# 9. load_blueprints skips invalid files and candidates/
# ---------------------------------------------------------------------------

def test_load_blueprints_skips_invalid_and_candidates(tmp_path):
    valid_wrapper = {
        "id": "clinic",
        "aliases": ["clinic management", "medical center"],
        "spec": {
            "app_name": "ClinicApp",
            "theme": "midnight",
            "roles": ["doctor"],
            "entities": [
                {
                    "name": "Patient",
                    "fields": [{"name": "full_name", "type": "text", "required": True}],
                    "permissions": {"doctor": "crud"},
                }
            ],
        },
    }

    # Valid file
    (tmp_path / "clinic.json").write_text(json.dumps(valid_wrapper), encoding="utf-8")

    # Corrupt JSON file
    (tmp_path / "corrupt.json").write_text("{invalid json", encoding="utf-8")

    # Schema invalid JSON file (missing required fields)
    (tmp_path / "bad_schema.json").write_text(json.dumps({"id": "broken"}), encoding="utf-8")

    # Non-json file
    (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")

    # candidates/ subfolder
    cand_dir = tmp_path / "candidates"
    cand_dir.mkdir()
    cand_wrapper = copy.deepcopy(valid_wrapper)
    cand_wrapper["id"] = "candidate_clinic"
    (cand_dir / "candidate_clinic.json").write_text(json.dumps(cand_wrapper), encoding="utf-8")

    loaded = load_blueprints(tmp_path)

    assert "clinic" in loaded
    assert isinstance(loaded["clinic"], BlueprintWrapper)
    assert "corrupt" not in loaded
    assert "bad_schema" not in loaded
    assert "candidate_clinic" not in loaded
    assert len(loaded) == 1


# ---------------------------------------------------------------------------
# 10. TfidfFallback returns right domain for gym prompt
# ---------------------------------------------------------------------------

def test_tfidf_fallback_gym_domain():
    # Test using real blueprints/ directory
    clf = TfidfFallback()
    best_id, sim = clf.best("gym with trainers and members")
    assert best_id == "gym"
    assert sim > 0.0


def test_tfidf_fallback_handbuilt(tmp_path):
    # Test with custom hand-built blueprints in tmp_path
    lib_bp = {
        "id": "library",
        "aliases": ["book lending", "library catalog"],
        "spec": {
            "app_name": "LibraryApp",
            "theme": "midnight",
            "roles": ["librarian"],
            "entities": [
                {
                    "name": "Book",
                    "fields": [{"name": "title", "type": "text", "required": True}],
                    "permissions": {"librarian": "crud"},
                }
            ],
        },
    }
    gym_bp = {
        "id": "gym",
        "aliases": ["fitness center", "workout tracker"],
        "spec": {
            "app_name": "GymApp",
            "theme": "midnight",
            "roles": ["trainer", "member"],
            "entities": [
                {
                    "name": "Trainer",
                    "fields": [{"name": "name", "type": "text", "required": True}],
                    "permissions": {"trainer": "crud", "member": "r"},
                }
            ],
        },
    }

    (tmp_path / "library.json").write_text(json.dumps(lib_bp), encoding="utf-8")
    (tmp_path / "gym.json").write_text(json.dumps(gym_bp), encoding="utf-8")

    clf = TfidfFallback(tmp_path)
    best_id, sim = clf.best("gym with trainers and members")
    assert best_id == "gym"
    assert sim > 0.0

    best_lib, sim_lib = clf.best("book library catalog")
    assert best_lib == "library"
    assert sim_lib > 0.0
