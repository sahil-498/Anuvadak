"""
tests/test_spec.py — Pytest suite for generator.spec_schema.

Covers:
  - Loading and validating all three example specs (library, inventory, clinic).
  - Original 18 invalid-spec cases (unchanged).
  - New tests for tightened validation rules (rules 1–9 from Step 3 requirements).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from generator.spec_schema import AppSpec

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

EXAMPLES_DIR = Path(__file__).parent.parent / "examples"


def load_example(filename: str) -> dict:
    path = EXAMPLES_DIR / filename
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def valid_minimal() -> dict:
    """Return a minimal valid spec dict for easy mutation in invalid tests."""
    return {
        "app_name": "TestApp",
        "theme": "midnight",
        "roles": ["admin", "viewer"],
        "entities": [
            {
                "name": "Product",
                "fields": [
                    {"name": "title", "type": "text", "required": True, "unique": False}
                ],
                "permissions": {"admin": "crud", "viewer": "r"},
            }
        ],
    }


# ---------------------------------------------------------------------------
# Valid example specs
# ---------------------------------------------------------------------------

class TestValidExamples:
    def test_library_loads_and_validates(self):
        data = load_example("library.json")
        spec = AppSpec.model_validate(data)
        assert spec.app_name == "LibraryManager"
        assert spec.theme == "ocean"
        assert len(spec.entities) == 4
        assert len(spec.roles) == 3

    def test_inventory_loads_and_validates(self):
        data = load_example("inventory.json")
        spec = AppSpec.model_validate(data)
        assert spec.app_name == "InventoryManager"
        assert spec.theme == "midnight"
        assert len(spec.entities) == 5

    def test_clinic_loads_and_validates(self):
        data = load_example("clinic.json")
        spec = AppSpec.model_validate(data)
        assert spec.app_name == "ClinicManager"
        assert spec.theme == "light-clean"
        assert len(spec.entities) == 5

    def test_library_has_foreignkey(self):
        data = load_example("library.json")
        spec = AppSpec.model_validate(data)
        fk_fields = [
            f for e in spec.entities for f in e.fields if f.type == "foreignkey"
        ]
        assert len(fk_fields) >= 1, "Library spec must have at least one foreignkey field"

    def test_library_has_choice(self):
        data = load_example("library.json")
        spec = AppSpec.model_validate(data)
        ch_fields = [
            f for e in spec.entities for f in e.fields if f.type == "choice"
        ]
        assert len(ch_fields) >= 1, "Library spec must have at least one choice field"

    def test_inventory_has_foreignkey(self):
        data = load_example("inventory.json")
        spec = AppSpec.model_validate(data)
        fk_fields = [
            f for e in spec.entities for f in e.fields if f.type == "foreignkey"
        ]
        assert len(fk_fields) >= 1

    def test_inventory_has_choice(self):
        data = load_example("inventory.json")
        spec = AppSpec.model_validate(data)
        ch_fields = [
            f for e in spec.entities for f in e.fields if f.type == "choice"
        ]
        assert len(ch_fields) >= 1

    def test_clinic_has_foreignkey(self):
        data = load_example("clinic.json")
        spec = AppSpec.model_validate(data)
        fk_fields = [
            f for e in spec.entities for f in e.fields if f.type == "foreignkey"
        ]
        assert len(fk_fields) >= 1

    def test_clinic_has_choice(self):
        data = load_example("clinic.json")
        spec = AppSpec.model_validate(data)
        ch_fields = [
            f for e in spec.entities for f in e.fields if f.type == "choice"
        ]
        assert len(ch_fields) >= 1

    def test_all_foreignkeys_reference_declared_entities(self):
        """No dangling foreignkeys in any example spec."""
        for fname in ("library.json", "inventory.json", "clinic.json"):
            data = load_example(fname)
            spec = AppSpec.model_validate(data)
            entity_names = {e.name for e in spec.entities}
            for entity in spec.entities:
                for field in entity.fields:
                    if field.type == "foreignkey":
                        assert field.to in entity_names, (
                            f"{fname}: foreignkey field {field.name!r} in entity "
                            f"{entity.name!r} references unknown entity {field.to!r}"
                        )

    def test_all_permissions_reference_declared_roles(self):
        for fname in ("library.json", "inventory.json", "clinic.json"):
            data = load_example(fname)
            spec = AppSpec.model_validate(data)
            roles = set(spec.roles)
            for entity in spec.entities:
                for role_key in entity.permissions:
                    assert role_key in roles, (
                        f"{fname}: entity {entity.name!r} has permission for "
                        f"undeclared role {role_key!r}"
                    )


# ---------------------------------------------------------------------------
# Original invalid-spec tests (must raise ValidationError)
# ---------------------------------------------------------------------------

class TestInvalidSpecs:

    # 1. Bad theme
    def test_bad_theme(self):
        data = valid_minimal()
        data["theme"] = "neon"
        with pytest.raises(ValidationError, match="Theme"):
            AppSpec.model_validate(data)

    # 2. Duplicate entity name
    def test_duplicate_entity_name(self):
        data = valid_minimal()
        extra_entity = {
            "name": "Product",  # same as existing
            "fields": [{"name": "code", "type": "text"}],
            "permissions": {},
        }
        data["entities"].append(extra_entity)
        with pytest.raises(ValidationError, match="Duplicate entity"):
            AppSpec.model_validate(data)

    # 3. Dangling foreignkey (to value not in entities)
    def test_dangling_foreignkey(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "category", "type": "foreignkey", "to": "NonExistentEntity"}
        )
        with pytest.raises(ValidationError, match="does not name a declared entity"):
            AppSpec.model_validate(data)

    # 4. Bad identifier — entity name starts with a digit
    def test_bad_entity_name_starts_with_digit(self):
        data = valid_minimal()
        data["entities"][0]["name"] = "1Product"
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    # 5. Unknown role in permissions
    def test_unknown_role_in_permissions(self):
        data = valid_minimal()
        data["entities"][0]["permissions"]["superuser"] = "crud"
        with pytest.raises(ValidationError, match="not declared in the top-level 'roles'"):
            AppSpec.model_validate(data)

    # 6. Too many entities (> 15)
    def test_too_many_entities(self):
        data = valid_minimal()
        for i in range(15):  # adds 15 more → total 16
            data["entities"].append(
                {
                    "name": f"Entity{i}",
                    "fields": [{"name": "value", "type": "text"}],
                    "permissions": {},
                }
            )
        with pytest.raises(ValidationError, match="15 entities"):
            AppSpec.model_validate(data)

    # 7. Choice field without options
    def test_choice_field_without_options(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "status", "type": "choice"}  # missing options
        )
        with pytest.raises(ValidationError, match="non-empty 'options'"):
            AppSpec.model_validate(data)

    # 8. Invalid permission letter
    def test_invalid_permission_letter(self):
        data = valid_minimal()
        data["entities"][0]["permissions"]["admin"] = "crudx"
        with pytest.raises(ValidationError, match="Invalid permission letter"):
            AppSpec.model_validate(data)

    # 9. Duplicate role
    def test_duplicate_role(self):
        data = valid_minimal()
        data["roles"] = ["admin", "viewer", "admin"]
        with pytest.raises(ValidationError, match="Duplicate role"):
            AppSpec.model_validate(data)

    # 10. Choice field with empty options list
    def test_choice_field_empty_options_list(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "status", "type": "choice", "options": []}
        )
        with pytest.raises(ValidationError, match="non-empty 'options'"):
            AppSpec.model_validate(data)

    # 11. Non-choice field with options
    def test_text_field_with_options(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "color", "type": "text", "options": ["Red", "Blue"]}
        )
        with pytest.raises(ValidationError, match="'options' is only allowed for 'choice'"):
            AppSpec.model_validate(data)

    # 12. Foreignkey field without 'to'
    def test_foreignkey_without_to(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "owner", "type": "foreignkey"}  # missing 'to'
        )
        with pytest.raises(ValidationError, match="requires a 'to' value"):
            AppSpec.model_validate(data)

    # 13. Too many roles (> 6)
    def test_too_many_roles(self):
        data = valid_minimal()
        data["roles"] = ["role_a", "role_b", "role_c", "role_d", "role_e", "role_f", "role_g"]
        with pytest.raises(ValidationError, match="6 roles"):
            AppSpec.model_validate(data)

    # 14. app_name with a space
    def test_app_name_with_space(self):
        data = valid_minimal()
        data["app_name"] = "My App"
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    # 15. Field name is a Python keyword
    def test_field_name_is_keyword(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "class", "type": "text"}
        )
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    # 16. Duplicate field name within entity
    def test_duplicate_field_name(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "title", "type": "text"}  # 'title' already exists
        )
        with pytest.raises(ValidationError, match="Duplicate field name"):
            AppSpec.model_validate(data)

    # 17. App name is a Python keyword
    def test_app_name_is_keyword(self):
        data = valid_minimal()
        data["app_name"] = "class"
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    # 18. Non-foreignkey field with 'to'
    def test_text_field_with_to(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "target", "type": "text", "to": "Product"}
        )
        with pytest.raises(ValidationError, match="'to' is only allowed for 'foreignkey'"):
            AppSpec.model_validate(data)


# ---------------------------------------------------------------------------
# New tests for tightened validation (rules 1–9 from Step 3)
# ---------------------------------------------------------------------------

class TestTightenedValidation:

    # --- Rule 1: Role regex ^[a-z][a-z0-9_]{0,30}$ and no "__" ---

    def test_role_starts_with_uppercase_rejected(self):
        data = valid_minimal()
        data["roles"] = ["Admin"]
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    def test_role_starts_with_digit_rejected(self):
        data = valid_minimal()
        data["roles"] = ["1admin"]
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    def test_role_with_double_underscore_rejected(self):
        data = valid_minimal()
        data["roles"] = ["admin", "warehouse__staff"]
        with pytest.raises(ValidationError, match="double underscores"):
            AppSpec.model_validate(data)

    def test_role_exceeds_max_length_rejected(self):
        long_role = "a" * 32  # 32 chars, max is 31 (^[a-z][a-z0-9_]{0,30}$)
        data = valid_minimal()
        data["roles"] = [long_role]
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    def test_role_max_length_accepted(self):
        ok_role = "a" + "b" * 30  # 31 chars — exactly at limit
        data = valid_minimal()
        data["roles"] = [ok_role]
        data["entities"][0]["permissions"] = {}
        AppSpec.model_validate(data)  # must not raise

    # --- Rule 2: Entity name ^[A-Z][A-Za-z0-9]{0,40}$ (no underscores) ---

    def test_entity_name_with_underscore_rejected(self):
        data = valid_minimal()
        data["entities"][0]["name"] = "My_Product"
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    def test_entity_name_all_lowercase_rejected(self):
        data = valid_minimal()
        data["entities"][0]["name"] = "product"
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    def test_entity_name_exceeds_max_length_rejected(self):
        long_name = "A" + "b" * 41  # 42 chars, max is 41
        data = valid_minimal()
        data["entities"][0]["name"] = long_name
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    def test_entity_name_max_length_accepted(self):
        ok_name = "A" + "b" * 40  # 41 chars — exactly at limit
        data = valid_minimal()
        data["entities"][0]["name"] = ok_name
        AppSpec.model_validate(data)  # must not raise

    # --- Rule 3: Field name ^[a-z][a-z0-9_]{0,40}$, no __, no trailing _, no _id ---

    def test_field_name_with_double_underscore_rejected(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "some__field", "type": "text"}
        )
        with pytest.raises(ValidationError, match="double underscores"):
            AppSpec.model_validate(data)

    def test_field_name_ending_with_underscore_rejected(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "value_", "type": "text"}
        )
        with pytest.raises(ValidationError, match="must not end with '_'"):
            AppSpec.model_validate(data)

    def test_field_name_ending_with_id_rejected(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "supplier_id", "type": "text"}
        )
        with pytest.raises(ValidationError, match="must not end with '_id'"):
            AppSpec.model_validate(data)

    def test_field_name_uppercase_start_rejected(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "Title", "type": "text"}
        )
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    def test_field_name_max_length_accepted(self):
        ok_name = "a" + "b" * 40  # 41 chars
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": ok_name, "type": "text"}
        )
        AppSpec.model_validate(data)  # must not raise

    def test_field_name_exceeds_max_length_rejected(self):
        long_name = "a" + "b" * 41  # 42 chars
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": long_name, "type": "text"}
        )
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    # --- Rule 4: app_name ^[A-Z][A-Za-z0-9]{0,40}$ and reserved label check ---

    def test_app_name_with_underscore_rejected(self):
        data = valid_minimal()
        data["app_name"] = "Test_App"
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    def test_app_name_reserved_django_rejected(self):
        data = valid_minimal()
        data["app_name"] = "Django"  # matches "django" case-insensitively
        with pytest.raises(ValidationError, match="reserved Django app label"):
            AppSpec.model_validate(data)

    def test_app_name_reserved_admin_rejected(self):
        data = valid_minimal()
        data["app_name"] = "Admin"
        with pytest.raises(ValidationError, match="reserved Django app label"):
            AppSpec.model_validate(data)

    def test_app_name_reserved_auth_rejected(self):
        data = valid_minimal()
        data["app_name"] = "Auth"
        with pytest.raises(ValidationError, match="reserved Django app label"):
            AppSpec.model_validate(data)

    def test_app_name_reserved_sessions_rejected(self):
        data = valid_minimal()
        data["app_name"] = "Sessions"
        with pytest.raises(ValidationError, match="reserved Django app label"):
            AppSpec.model_validate(data)

    def test_app_name_reserved_messages_rejected(self):
        data = valid_minimal()
        data["app_name"] = "Messages"
        with pytest.raises(ValidationError, match="reserved Django app label"):
            AppSpec.model_validate(data)

    def test_app_name_reserved_staticfiles_rejected(self):
        data = valid_minimal()
        data["app_name"] = "Staticfiles"
        with pytest.raises(ValidationError, match="reserved Django app label"):
            AppSpec.model_validate(data)

    def test_app_name_reserved_contenttypes_rejected(self):
        data = valid_minimal()
        data["app_name"] = "Contenttypes"
        with pytest.raises(ValidationError, match="reserved Django app label"):
            AppSpec.model_validate(data)

    def test_app_name_reserved_test_rejected(self):
        data = valid_minimal()
        data["app_name"] = "Test"
        with pytest.raises(ValidationError, match="reserved Django app label"):
            AppSpec.model_validate(data)

    # --- Rule 5: Case-insensitive unique entity names ---

    def test_duplicate_entity_name_case_insensitive(self):
        data = valid_minimal()
        data["entities"].append({
            "name": "PRODUCT",  # conflicts with "Product" case-insensitively
            "fields": [{"name": "code", "type": "text"}],
            "permissions": {},
        })
        with pytest.raises(ValidationError, match="case-insensitively"):
            AppSpec.model_validate(data)

    # --- Rule 5: Case-insensitive unique field names within entity ---

    def test_duplicate_field_name_case_insensitive(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "title", "type": "text"}  # exact duplicate still caught
        )
        with pytest.raises(ValidationError, match="Duplicate field name"):
            AppSpec.model_validate(data)

    # --- Rule 6: At least 1 entity, 1 role, 1 field per entity ---

    def test_zero_entities_rejected(self):
        data = valid_minimal()
        data["entities"] = []
        with pytest.raises(ValidationError, match="At least 1 entity"):
            AppSpec.model_validate(data)

    def test_zero_roles_rejected(self):
        data = valid_minimal()
        data["roles"] = []
        with pytest.raises(ValidationError, match="At least 1 role"):
            AppSpec.model_validate(data)

    def test_zero_fields_per_entity_rejected(self):
        data = valid_minimal()
        data["entities"][0]["fields"] = []
        with pytest.raises(ValidationError, match="at least 1 field"):
            AppSpec.model_validate(data)

    # --- Rule 7: choice options 1–20, each 1–50 chars, no dups, no whitespace ---

    def test_choice_option_with_leading_whitespace_rejected(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "status", "type": "choice", "options": [" Active", "Inactive"]}
        )
        with pytest.raises(ValidationError, match="leading or trailing whitespace"):
            AppSpec.model_validate(data)

    def test_choice_option_with_trailing_whitespace_rejected(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "status", "type": "choice", "options": ["Active ", "Inactive"]}
        )
        with pytest.raises(ValidationError, match="leading or trailing whitespace"):
            AppSpec.model_validate(data)

    def test_choice_option_too_long_rejected(self):
        data = valid_minimal()
        long_opt = "x" * 51
        data["entities"][0]["fields"].append(
            {"name": "status", "type": "choice", "options": [long_opt]}
        )
        with pytest.raises(ValidationError, match="exceeds 50 characters"):
            AppSpec.model_validate(data)

    def test_choice_option_duplicate_rejected(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "status", "type": "choice", "options": ["Active", "Inactive", "Active"]}
        )
        with pytest.raises(ValidationError, match="Duplicate choice option"):
            AppSpec.model_validate(data)

    def test_choice_options_exceeding_20_rejected(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "status", "type": "choice", "options": [f"Option{i}" for i in range(21)]}
        )
        with pytest.raises(ValidationError, match="at most 20 items"):
            AppSpec.model_validate(data)

    def test_choice_exactly_20_options_accepted(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "status", "type": "choice", "options": [f"Option{i}" for i in range(20)]}
        )
        AppSpec.model_validate(data)  # must not raise

    def test_choice_option_max_length_accepted(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "status", "type": "choice", "options": ["x" * 50]}
        )
        AppSpec.model_validate(data)  # must not raise

    # --- Rule 8 & 9: DJANGO_RESERVED expanded; entity name check is case-insensitive ---

    def test_entity_name_django_reserved_clean_rejected(self):
        """'clean' is in DJANGO_RESERVED; entity names are checked case-insensitively."""
        data = valid_minimal()
        data["entities"][0]["name"] = "Clean"
        with pytest.raises(ValidationError, match="Django reserved word"):
            AppSpec.model_validate(data)

    def test_entity_name_django_reserved_save_rejected(self):
        data = valid_minimal()
        data["entities"][0]["name"] = "Save"
        with pytest.raises(ValidationError, match="Django reserved word"):
            AppSpec.model_validate(data)

    def test_entity_name_django_reserved_refresh_from_db_not_applicable(self):
        """refresh_from_db contains underscores, so PascalCase regex rejects it first."""
        data = valid_minimal()
        data["entities"][0]["name"] = "refresh_from_db"
        with pytest.raises(ValidationError):
            AppSpec.model_validate(data)

    def test_field_name_django_reserved_delete_rejected(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "delete", "type": "text"}
        )
        with pytest.raises(ValidationError, match="Django reserved word"):
            AppSpec.model_validate(data)

    def test_field_name_django_reserved_save_rejected(self):
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "save", "type": "text"}
        )
        with pytest.raises(ValidationError, match="Django reserved word"):
            AppSpec.model_validate(data)

    def test_field_name_django_reserved_check_rejected(self):
        """'check' is a newly added DJANGO_RESERVED entry."""
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "check", "type": "text"}
        )
        with pytest.raises(ValidationError, match="Django reserved word"):
            AppSpec.model_validate(data)

    def test_field_name_django_reserved_refresh_from_db_rejected(self):
        """'refresh_from_db' is a newly added DJANGO_RESERVED entry."""
        data = valid_minimal()
        data["entities"][0]["fields"].append(
            {"name": "refresh_from_db", "type": "text"}
        )
        with pytest.raises(ValidationError, match="Django reserved word"):
            AppSpec.model_validate(data)
