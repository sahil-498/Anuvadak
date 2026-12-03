"""
tests/test_blueprints.py
Tests for generator/make_blueprints.py using a fake Groq client.
No real network or Groq calls are made.
"""

from __future__ import annotations
import json
import pathlib
import pytest

from generator.make_blueprints import (
    ALL_DOMAINS, DOMAIN_ALIASES, EXAMPLE_DOMAINS, RateLimitError,
    _RULES_BLOCK, _build_from_example, _parse_and_validate_spec,
    normalize_spec, main,
)
from generator.spec_schema import AppSpec, BlueprintWrapper


@pytest.fixture(autouse=True)
def mock_env(monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "test-model")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr("generator.make_blueprints.load_dotenv", lambda *args, **kwargs: None)


_VALID_SPEC = {
    "app_name": "SchoolManager", "theme": "midnight",
    "roles": ["admin", "teacher", "student"],
    "entities": [
        {"name": "Department", "fields": [
            {"name": "name", "type": "text", "required": True, "unique": True},
            {"name": "code", "type": "text", "required": True, "unique": True},
        ], "permissions": {"admin": "crud", "teacher": "r", "student": "r"}},
        {"name": "Course", "fields": [
            {"name": "title", "type": "text", "required": True, "unique": True},
            {"name": "department", "type": "foreignkey", "to": "Department",
             "required": True, "unique": False},
            {"name": "level", "type": "choice", "required": True, "unique": False,
             "options": ["Beginner", "Intermediate", "Advanced"]},
        ], "permissions": {"admin": "crud", "teacher": "ru", "student": "r"}},
        {"name": "Enrollment", "fields": [
            {"name": "course", "type": "foreignkey", "to": "Course",
             "required": True, "unique": False},
            {"name": "enrolled_on", "type": "date", "required": True, "unique": False},
        ], "permissions": {"admin": "crud", "teacher": "r", "student": "r"}},
    ],
}
_VALID_SPEC_JSON = json.dumps(_VALID_SPEC)

class _FakeChoice:
    def __init__(self, content):
        self.message = type("M", (), {"content": content})()
class _FakeResponse:
    def __init__(self, content):
        self.choices = [_FakeChoice(content)]
class _FakeGroqSuccess:
    def __init__(self): self.call_count = 0
    chat = property(lambda s: s); completions = property(lambda s: s)
    def create(self, **kw): self.call_count += 1; return _FakeResponse(_VALID_SPEC_JSON)
class _FakeGroqInvalidThenValid:
    def __init__(self): self.call_count = 0
    chat = property(lambda s: s); completions = property(lambda s: s)
    def create(self, **kw):
        self.call_count += 1
        return _FakeResponse("{ bad" if self.call_count == 1 else _VALID_SPEC_JSON)
class _FakeGroqAlwaysFail:
    def __init__(self): self.call_count = 0
    chat = property(lambda s: s); completions = property(lambda s: s)
    def create(self, **kw): self.call_count += 1; return _FakeResponse('{"bad":"data"}')
class _FakeGroqRateLimit:
    def __init__(self): self.call_count = 0
    chat = property(lambda s: s); completions = property(lambda s: s)
    def create(self, **kw): self.call_count += 1; raise Exception("Error 429 rate_limit exceeded")


class TestExampleDomains:
    def test_library_builds_without_client(self, tmp_path):
        result = main(domains=["library"], blueprints_dir=tmp_path, groq_client=None)
        assert "library" in result["created"]
        assert result["failed"] == []
        out = tmp_path / "library.json"
        assert out.exists()
        data = json.loads(out.read_text())
        assert data["id"] == "library"
        BlueprintWrapper.model_validate(data)

    def test_inventory_builds_without_client(self, tmp_path):
        result = main(domains=["inventory"], blueprints_dir=tmp_path, groq_client=None)
        assert "inventory" in result["created"]
        BlueprintWrapper.model_validate(json.loads((tmp_path / "inventory.json").read_text()))

    def test_clinic_builds_without_client(self, tmp_path):
        result = main(domains=["clinic"], blueprints_dir=tmp_path, groq_client=None)
        assert "clinic" in result["created"]
        BlueprintWrapper.model_validate(json.loads((tmp_path / "clinic.json").read_text()))

    def test_all_three_example_domains(self, tmp_path):
        result = main(domains=["library","inventory","clinic"], blueprints_dir=tmp_path, groq_client=None)
        assert set(result["created"]) == {"library","inventory","clinic"}
        assert result["skipped"] == [] and result["failed"] == []

    def test_example_domain_aliases_length(self, tmp_path):
        for domain in EXAMPLE_DOMAINS:
            aliases = DOMAIN_ALIASES[domain]
            assert 3 <= len(aliases) <= 6

class TestGroqSuccess:
    def test_single_groq_domain(self, tmp_path):
        client = _FakeGroqSuccess()
        result = main(domains=["school"], blueprints_dir=tmp_path, groq_client=client)
        assert "school" in result["created"] and result["failed"] == []
        data = json.loads((tmp_path / "school.json").read_text())
        assert data["id"] == "school"
        BlueprintWrapper.model_validate(data)

    def test_groq_client_called_once_for_single_domain(self, tmp_path):
        client = _FakeGroqSuccess()
        main(domains=["school"], blueprints_dir=tmp_path, groq_client=client)
        assert client.call_count == 1

    def test_groq_output_file_contains_spec(self, tmp_path):
        client = _FakeGroqSuccess()
        main(domains=["hr"], blueprints_dir=tmp_path, groq_client=client)
        data = json.loads((tmp_path / "hr.json").read_text())
        assert "spec" in data
        AppSpec.model_validate(data["spec"])


class TestRetryOnInvalidJSON:
    def test_retry_succeeds_on_second_attempt(self, tmp_path):
        client = _FakeGroqInvalidThenValid()
        result = main(domains=["gym"], blueprints_dir=tmp_path, groq_client=client)
        assert "gym" in result["created"] and result["failed"] == []

    def test_retry_calls_client_twice(self, tmp_path):
        client = _FakeGroqInvalidThenValid()
        main(domains=["gym"], blueprints_dir=tmp_path, groq_client=client)
        assert client.call_count == 2

    def test_retry_output_is_valid_blueprint(self, tmp_path):
        client = _FakeGroqInvalidThenValid()
        main(domains=["gym"], blueprints_dir=tmp_path, groq_client=client)
        BlueprintWrapper.model_validate(json.loads((tmp_path / "gym.json").read_text()))


class TestAllAttemptsFail:
    def test_domain_goes_to_failed(self, tmp_path):
        client = _FakeGroqAlwaysFail()
        result = main(domains=["hotel"], blueprints_dir=tmp_path, groq_client=client)
        assert "hotel" in result["failed"] and "hotel" not in result["created"]

    def test_no_file_written_on_failure(self, tmp_path):
        client = _FakeGroqAlwaysFail()
        main(domains=["hotel"], blueprints_dir=tmp_path, groq_client=client)
        assert not (tmp_path / "hotel.json").exists()

    def test_three_attempts_made(self, tmp_path):
        client = _FakeGroqAlwaysFail()
        main(domains=["hotel"], blueprints_dir=tmp_path, groq_client=client)
        assert client.call_count == 3


class TestSkipExisting:
    def test_existing_file_is_skipped(self, tmp_path):
        (tmp_path / "school.json").write_text('{}', encoding="utf-8")
        client = _FakeGroqSuccess()
        result = main(domains=["school"], blueprints_dir=tmp_path, groq_client=client)
        assert "school" in result["skipped"] and "school" not in result["created"]

    def test_groq_not_called_for_skipped_domain(self, tmp_path):
        (tmp_path / "school.json").write_text('{}', encoding="utf-8")
        client = _FakeGroqSuccess()
        main(domains=["school"], blueprints_dir=tmp_path, groq_client=client)
        assert client.call_count == 0

    def test_skip_does_not_overwrite_file(self, tmp_path):
        sentinel = '{"sentinel": true}'
        (tmp_path / "school.json").write_text(sentinel, encoding="utf-8")
        main(domains=["school"], blueprints_dir=tmp_path, groq_client=_FakeGroqSuccess())
        assert (tmp_path / "school.json").read_text() == sentinel

    def test_example_domain_skipped_if_file_exists(self, tmp_path):
        (tmp_path / "library.json").write_text('{}', encoding="utf-8")
        result = main(domains=["library"], blueprints_dir=tmp_path, groq_client=None)
        assert "library" in result["skipped"]

    def test_mix_of_skipped_and_created(self, tmp_path):
        (tmp_path / "inventory.json").write_text('{}', encoding="utf-8")
        result = main(domains=["library","inventory"], blueprints_dir=tmp_path, groq_client=None)
        assert "library" in result["created"] and "inventory" in result["skipped"]

class TestRateLimitStop:
    @pytest.fixture(autouse=True)
    def no_real_wait_for_fake_rate_limits(self, monkeypatch):
        monkeypatch.setattr("generator.make_blueprints.time.sleep", lambda _: None)

    def test_rate_limit_stops_processing(self, tmp_path):
        client = _FakeGroqRateLimit()
        result = main(domains=["school","hr","gym"], blueprints_dir=tmp_path, groq_client=client)
        total = len(result["created"]) + len(result["skipped"]) + len(result["failed"])
        assert total < 3

    def test_rate_limit_domain_in_failed(self, tmp_path):
        result = main(domains=["school"], blueprints_dir=tmp_path, groq_client=_FakeGroqRateLimit())
        assert "school" in result["failed"]

    def test_rate_limit_no_file_written(self, tmp_path):
        main(domains=["school"], blueprints_dir=tmp_path, groq_client=_FakeGroqRateLimit())
        assert not (tmp_path / "school.json").exists()


class TestParseAndValidateSpec:
    def test_valid_spec_returns_appspec(self):
        spec, errors = _parse_and_validate_spec(_VALID_SPEC_JSON)
        assert spec is not None and errors == [] and isinstance(spec, AppSpec)

    def test_invalid_json_returns_error(self):
        spec, errors = _parse_and_validate_spec("not json")
        assert spec is None and len(errors) > 0 and "JSON parse error" in errors[0]

    def test_invalid_schema_returns_errors(self):
        spec, errors = _parse_and_validate_spec(json.dumps({"app_name": "ok", "theme": "midnight"}))
        assert spec is None and len(errors) > 0

    def test_empty_string_returns_error(self):
        spec, errors = _parse_and_validate_spec("")
        assert spec is None and len(errors) > 0


class TestBuildFromExample:
    def test_library_example(self):
        w = _build_from_example("library")
        assert w.id == "library" and isinstance(w.spec, AppSpec) and len(w.aliases) >= 3

    def test_inventory_example(self):
        assert _build_from_example("inventory").id == "inventory"

    def test_clinic_example(self):
        assert _build_from_example("clinic").id == "clinic"


class TestSummaryStructure:
    def test_summary_has_three_keys(self, tmp_path):
        result = main(domains=["library"], blueprints_dir=tmp_path, groq_client=None)
        assert set(result.keys()) == {"created", "skipped", "failed"}

    def test_all_domains_accounted_for(self, tmp_path):
        domains = ["library", "inventory"]
        result = main(domains=domains, blueprints_dir=tmp_path, groq_client=None)
        all_returned = result["created"] + result["skipped"] + result["failed"]
        for d in domains:
            assert all_returned.count(d) == 1


class TestDomainMetadata:
    def test_all_domains_have_aliases(self):
        for domain in ALL_DOMAINS:
            assert domain in DOMAIN_ALIASES
            assert 3 <= len(DOMAIN_ALIASES[domain]) <= 6

    def test_registered_blueprints_have_aliases(self):
        from generator.blueprint_registry import BLUEPRINT_REGISTRY
        assert set(BLUEPRINT_REGISTRY) == set(DOMAIN_ALIASES)
        for blueprint_id in BLUEPRINT_REGISTRY:
            wrapper = json.loads((pathlib.Path(__file__).resolve().parent.parent / "blueprints" / f"{blueprint_id}.json").read_text(encoding="utf-8"))
            assert DOMAIN_ALIASES[blueprint_id] == wrapper["aliases"]

    def test_example_domains_subset_of_all(self):
        for domain in EXAMPLE_DOMAINS:
            assert domain in ALL_DOMAINS

    def test_total_domain_count(self):
        assert len(ALL_DOMAINS) == 25

    def test_no_duplicate_domains(self):
        assert len(ALL_DOMAINS) == len(set(ALL_DOMAINS))


class TestBlueprintIdEqualsFilename:
    def test_id_matches_filename(self, tmp_path):
        main(domains=["school"], blueprints_dir=tmp_path, groq_client=_FakeGroqSuccess())
        data = json.loads((tmp_path / "school.json").read_text())
        assert data["id"] == "school"

    def test_example_id_matches_filename(self, tmp_path):
        main(domains=["library"], blueprints_dir=tmp_path, groq_client=None)
        data = json.loads((tmp_path / "library.json").read_text())
        assert data["id"] == "library"


class TestMultipleDomains:
    def test_two_groq_domains(self, tmp_path, monkeypatch):
        monkeypatch.setattr("generator.make_blueprints.time.sleep", lambda _: None)
        client = _FakeGroqSuccess()
        result = main(domains=["school","hr"], blueprints_dir=tmp_path, groq_client=client)
        assert set(result["created"]) == {"school","hr"} and result["failed"] == []

    def test_sleep_called_between_groq_domains(self, tmp_path, monkeypatch):
        calls: list = []
        monkeypatch.setattr("generator.make_blueprints.time.sleep", lambda s: calls.append(s))
        main(domains=["school","hr"], blueprints_dir=tmp_path, groq_client=_FakeGroqSuccess())
        assert len(calls) == 2 and all(s == 3 for s in calls)

    def test_example_domains_no_sleep(self, tmp_path, monkeypatch):
        calls: list = []
        monkeypatch.setattr("generator.make_blueprints.time.sleep", lambda s: calls.append(s))
        main(domains=["library","inventory","clinic"], blueprints_dir=tmp_path, groq_client=None)
        assert calls == []

class TestPromptContent:
    def test_rules_block_in_system_prompt(self):
        from generator.make_blueprints import _SYSTEM_PROMPT
        assert _RULES_BLOCK in _SYSTEM_PROMPT

    def test_system_prompt_contains_library_example(self):
        from generator.make_blueprints import _SYSTEM_PROMPT
        assert "LibraryManager" in _SYSTEM_PROMPT

    def test_entity_count_is_3_to_6(self):
        from generator.make_blueprints import _SYSTEM_PROMPT, _USER_PROMPT_TEMPLATE, _RULES_BLOCK, make_rules_block
        assert "3 to 6 entities" in _RULES_BLOCK
        assert "3-6 items" in _SYSTEM_PROMPT
        assert "3 to 6 entities" in _USER_PROMPT_TEMPLATE
        assert "Theme must be midnight" in make_rules_block("midnight")
        assert "Theme must be ocean" in make_rules_block("ocean")


class TestNormalizeSpecTypeAliases:
    def _make_raw(self, field_type):
        return {
            "app_name": "TestApp", "theme": "midnight", "roles": ["admin"],
            "entities": [{"name": "Root",
                "fields": [{"name": "root_title", "type": "text", "required": True, "unique": False},
                           {"name": "kind", "type": "choice", "required": True, "unique": False, "options": ["A", "B"]}],
                "permissions": {"admin": "crud"}},
                {"name": "Widget",
                "fields": [{"name": "title", "type": field_type, "required": True, "unique": False},
                           {"name": "root_ref", "type": "foreignkey", "to": "Root", "required": True, "unique": False}],
                "permissions": {"admin": "crud"}},
                {"name": "Child",
                "fields": [{"name": "title", "type": "text", "required": True, "unique": False},
                           {"name": "widget_ref", "type": "foreignkey", "to": "Widget", "required": True, "unique": False}],
                "permissions": {"admin": "crud"}},
            ],
        }

    @pytest.mark.parametrize("alias,expected", [
        ("string", "text"), ("char", "text"), ("CharField", "text"),
        ("charfield", "text"), ("varchar", "text"),
        ("textfield", "longtext"), ("TextField", "longtext"),
        ("integerfield", "integer"), ("IntegerField", "integer"), ("int", "integer"),
        ("decimalfield", "decimal"), ("DecimalField", "decimal"), ("float", "decimal"),
        ("booleanfield", "boolean"), ("BooleanField", "boolean"), ("bool", "boolean"),
        ("datefield", "date"), ("DateField", "date"),
        ("datetimefield", "datetime"), ("DateTimeField", "datetime"),
        ("ForeignKey", "foreignkey"), ("foreignkey", "foreignkey"),
        ("text", "text"), ("longtext", "longtext"), ("integer", "integer"),
        ("decimal", "decimal"), ("boolean", "boolean"), ("date", "date"),
        ("datetime", "datetime"), ("choice", "choice"),
    ])
    def test_type_alias_mapped(self, alias, expected):
        raw = self._make_raw(alias)
        result = normalize_spec(raw)
        got = result["entities"][1]["fields"][0]["type"]
        assert got == expected, f"alias={alias!r}: expected {expected!r}, got {got!r}"


class TestNormalizeSpecFieldsDict:
    def test_fields_dict_becomes_list(self):
        raw = {"app_name": "TestApp", "theme": "midnight", "roles": ["admin"],
            "entities": [{"name": "Root",
                "fields": [{"name": "root_title", "type": "text", "required": True, "unique": False},
                           {"name": "kind", "type": "choice", "required": True, "unique": False, "options": ["A", "B"]}],
                "permissions": {"admin": "crud"}},
                {"name": "Widget",
                "fields": {"title": {"type": "text", "required": True, "unique": False},
                           "count": {"type": "integer", "required": False, "unique": False},
                           "root_ref": {"type": "foreignkey", "to": "Root", "required": True, "unique": False}},
                "permissions": {"admin": "crud"}},
                {"name": "Child",
                "fields": [{"name": "title", "type": "text", "required": True, "unique": False},
                           {"name": "widget_ref", "type": "foreignkey", "to": "Widget", "required": True, "unique": False}],
                "permissions": {"admin": "crud"}}]}
        result = normalize_spec(raw)
        fields = result["entities"][1]["fields"]
        assert isinstance(fields, list) and len(fields) == 3
        assert {f["name"] for f in fields} == {"title", "count", "root_ref"}

    def test_fields_dict_preserves_type(self):
        raw = {"app_name": "TestApp", "theme": "midnight", "roles": ["admin"],
            "entities": [{"name": "Root",
                "fields": [{"name": "root_title", "type": "text", "required": True, "unique": False},
                           {"name": "kind", "type": "choice", "required": True, "unique": False, "options": ["A", "B"]}],
                "permissions": {"admin": "crud"}},
                {"name": "Widget",
                "fields": {"status": {"type": "choice", "required": True, "unique": False,
                                      "options": ["Active", "Inactive"]},
                           "root_ref": {"type": "foreignkey", "to": "Root", "required": True, "unique": False}},
                "permissions": {"admin": "crud"}},
                {"name": "Child",
                "fields": [{"name": "title", "type": "text", "required": True, "unique": False},
                           {"name": "widget_ref", "type": "foreignkey", "to": "Widget", "required": True, "unique": False}],
                "permissions": {"admin": "crud"}}]}
        result = normalize_spec(raw)
        field = result["entities"][1]["fields"][0]
        assert field["type"] == "choice" and field["options"] == ["Active", "Inactive"]

    def test_fields_dict_name_from_key(self):
        raw = {"app_name": "TestApp", "theme": "midnight", "roles": ["admin"],
            "entities": [{"name": "Root",
                "fields": [{"name": "root_title", "type": "text", "required": True, "unique": False},
                           {"name": "kind", "type": "choice", "required": True, "unique": False, "options": ["A", "B"]}],
                "permissions": {"admin": "crud"}},
                {"name": "Widget",
                "fields": {"my_field": {"type": "boolean", "required": True, "unique": False},
                           "root_ref": {"type": "foreignkey", "to": "Root", "required": True, "unique": False}},
                "permissions": {"admin": "crud"}},
                {"name": "Child",
                "fields": [{"name": "title", "type": "text", "required": True, "unique": False},
                           {"name": "widget_ref", "type": "foreignkey", "to": "Widget", "required": True, "unique": False}],
                "permissions": {"admin": "crud"}}]}
        result = normalize_spec(raw)
        assert result["entities"][1]["fields"][0]["name"] == "my_field"

class TestNormalizeSpecExtraKeysDropped:
    def _base(self, field_extra):
        return {"app_name": "TestApp", "theme": "midnight", "roles": ["admin"],
            "entities": [{"name": "Root",
                "fields": [{"name": "root_title", "type": "text", "required": True, "unique": False},
                           {"name": "kind", "type": "choice", "required": True, "unique": False, "options": ["A", "B"]}],
                "permissions": {"admin": "crud"}},
                {"name": "Widget", "fields": [field_extra, {"name": "root_ref", "type": "foreignkey", "to": "Root", "required": True, "unique": False}],
                "permissions": {"admin": "crud"}},
                {"name": "Child",
                "fields": [{"name": "title", "type": "text", "required": True, "unique": False},
                           {"name": "widget_ref", "type": "foreignkey", "to": "Widget", "required": True, "unique": False}],
                "permissions": {"admin": "crud"}}]}

    def test_max_length_dropped(self):
        raw = self._base({"name": "label", "type": "text", "required": True, "unique": False,
                          "max_length": 200})
        assert "max_length" not in normalize_spec(raw)["entities"][1]["fields"][0]

    def test_null_dropped(self):
        raw = self._base({"name": "count", "type": "integer", "required": False, "unique": False,
                          "null": True})
        assert "null" not in normalize_spec(raw)["entities"][1]["fields"][0]

    def test_multiple_extra_keys_dropped(self):
        raw = self._base({"name": "note", "type": "longtext", "required": False, "unique": False,
                          "max_length": 500, "null": True, "description": "A note",
                          "blank": True, "default": ""})
        field = normalize_spec(raw)["entities"][1]["fields"][0]
        assert set(field.keys()) <= {"name", "type", "required", "unique", "options", "to"}

    def test_valid_keys_kept(self):
        raw = self._base({"name": "status", "type": "choice", "required": True, "unique": False,
                          "options": ["New", "Done"], "max_length": 50})
        field = normalize_spec(raw)["entities"][1]["fields"][0]
        assert field["name"] == "status" and field["type"] == "choice"
        assert field["options"] == ["New", "Done"] and "max_length" not in field


class TestNormalizeSpecEntitiesDict:
    def test_entities_dict_becomes_list(self):
        raw = {"app_name": "TestApp", "theme": "midnight", "roles": ["admin"],
            "entities": {
                "Root": {"fields": [{"name": "root_title", "type": "text", "required": True, "unique": False},
                                    {"name": "kind", "type": "choice", "required": True, "unique": False, "options": ["A", "B"]}],
                         "permissions": {"admin": "crud"}},
                "Product": {"fields": [{"name": "sku", "type": "text",
                                        "required": True, "unique": True},
                                       {"name": "root_ref", "type": "foreignkey", "to": "Root", "required": True, "unique": False}],
                            "permissions": {"admin": "crud"}},
                "Order":   {"fields": [{"name": "total", "type": "decimal",
                                        "required": True, "unique": False},
                                       {"name": "product_ref", "type": "foreignkey", "to": "Product", "required": True, "unique": False}],
                            "permissions": {"admin": "crud"}},
            }}
        result = normalize_spec(raw)
        assert isinstance(result["entities"], list) and len(result["entities"]) == 3
        assert {e["name"] for e in result["entities"]} == {"Root", "Product", "Order"}

    def test_entities_dict_name_from_key(self):
        raw = {"app_name": "TestApp", "theme": "midnight", "roles": ["admin"],
            "entities": {
                "Root": {"fields": [{"name": "root_title", "type": "text", "required": True, "unique": False},
                                    {"name": "kind", "type": "choice", "required": True, "unique": False, "options": ["A", "B"]}],
                         "permissions": {"admin": "crud"}},
                "Product": {"fields": [{"name": "sku", "type": "text",
                                        "required": True, "unique": True},
                                       {"name": "root_ref", "type": "foreignkey", "to": "Root", "required": True, "unique": False}],
                            "permissions": {"admin": "crud"}},
                "Invoice": {
                "fields": [{"name": "amount", "type": "decimal", "required": True, "unique": False},
                           {"name": "product_ref", "type": "foreignkey", "to": "Product", "required": True, "unique": False}],
                "permissions": {"admin": "crud"}}}}
        result = normalize_spec(raw)
        # We don't guarantee the order since it comes from a dict, but one of them is Invoice.
        names = [e["name"] for e in result["entities"]]
        assert "Invoice" in names


class TestNormalizerIntegration:
    def test_string_and_ForeignKey_types_normalize(self):
        bad = {
            "app_name": "ShopManager", "theme": "midnight", "roles": ["admin", "staff"],
            "entities": [
                {"name": "Root", "fields": [
                    {"name": "root_title", "type": "text", "required": True, "unique": False},
                    {"name": "kind", "type": "choice", "required": True, "unique": False, "options": ["A", "B"]}],
                 "permissions": {"admin": "crud", "staff": "r"}},
                {"name": "Product", "fields": [
                    {"name": "sku", "type": "string", "required": True, "unique": True},
                    {"name": "category", "type": "choice", "required": False, "unique": False,
                     "options": ["Electronics", "Furniture"]},
                    {"name": "root_ref", "type": "foreignkey", "to": "Root", "required": True, "unique": False},
                ], "permissions": {"admin": "crud", "staff": "ru"}},
                {"name": "Order", "fields": [
                    {"name": "product", "type": "ForeignKey", "to": "Product",
                     "required": True, "unique": False},
                    {"name": "quantity", "type": "IntegerField", "required": True, "unique": False},
                ], "permissions": {"admin": "crud", "staff": "r"}},
            ]}
        spec, errors = _parse_and_validate_spec(json.dumps(bad))
        assert spec is not None, f"Expected valid spec, got errors: {errors}"
        assert errors == []

    def test_max_length_dropped_allows_validation(self):
        bad = {
            "app_name": "TaskApp", "theme": "midnight", "roles": ["admin", "user"],
            "entities": [
                {"name": "Root", "fields": [
                    {"name": "root_title", "type": "text", "required": True, "unique": False},
                    {"name": "kind", "type": "choice", "required": True, "unique": False, "options": ["A", "B"]}],
                 "permissions": {"admin": "crud", "user": "r"}},
                {"name": "Task", "fields": [
                    {"name": "title", "type": "text", "required": True, "unique": False,
                     "max_length": 255},
                    {"name": "priority", "type": "choice", "required": False, "unique": False,
                     "options": ["Low", "Medium", "High"]},
                    {"name": "root_ref", "type": "foreignkey", "to": "Root", "required": True, "unique": False},
                ], "permissions": {"admin": "crud", "user": "r"}},
                {"name": "Project", "fields": [
                    {"name": "name", "type": "text", "required": True, "unique": True},
                    {"name": "main_task", "type": "foreignkey", "to": "Task",
                     "required": False, "unique": False},
                ], "permissions": {"admin": "crud", "user": "r"}},
            ]}
        spec, errors = _parse_and_validate_spec(json.dumps(bad))
        assert spec is not None, f"Expected valid spec, got errors: {errors}"

    def test_fields_dict_normalizes_and_validates(self):
        bad = {
            "app_name": "StoreManager", "theme": "midnight", "roles": ["admin", "clerk"],
            "entities": [
                {"name": "Root", "fields": [
                    {"name": "root_title", "type": "text", "required": True, "unique": False},
                    {"name": "kind", "type": "choice", "required": True, "unique": False, "options": ["A", "B"]}],
                 "permissions": {"admin": "crud", "clerk": "r"}},
                {"name": "Item",
                 "fields": {"label": {"type": "text", "required": True, "unique": True},
                            "kind": {"type": "choice", "required": False, "unique": False,
                                     "options": ["TypeA", "TypeB"]},
                            "root_ref": {"type": "foreignkey", "to": "Root", "required": True, "unique": False}},
                 "permissions": {"admin": "crud", "clerk": "ru"}},
                {"name": "Sale",
                 "fields": {"item": {"type": "foreignkey", "to": "Item",
                                     "required": True, "unique": False},
                            "amount": {"type": "decimal", "required": True, "unique": False}},
                 "permissions": {"admin": "crud", "clerk": "r"}},
            ]}
        spec, errors = _parse_and_validate_spec(json.dumps(bad))
        assert spec is not None, f"Expected valid spec, got errors: {errors}"

    def test_retry_feedback_capped_to_five_errors(self):
        captured: list = []
        class _Cap:
            chat = property(lambda s: s); completions = property(lambda s: s)
            def create(self, **kw): captured.append(kw); return _FakeResponse(_VALID_SPEC_JSON)
        from generator.make_blueprints import _call_groq_with_retry
        many = [f"error #{i}" for i in range(10)]
        _call_groq_with_retry(_Cap(), "fake-model", "school", many)
        assert len(captured) == 1
        user_content = captured[0]["messages"][1]["content"]
        for i in range(5):
            assert f"error #{i}" in user_content
        for i in range(5, 10):
            assert f"error #{i}" not in user_content

    def test_max_tokens_set_on_groq_calls(self):
        captured: list = []
        class _Cap:
            chat = property(lambda s: s); completions = property(lambda s: s)
            def create(self, **kw): captured.append(kw); return _FakeResponse(_VALID_SPEC_JSON)
        from generator.make_blueprints import _call_groq, _call_groq_with_retry
        _call_groq(_Cap(), "fake-model", "school")
        _call_groq_with_retry(_Cap(), "fake-model", "school", ["err"])
        for kw in captured:
            assert "max_tokens" in kw
            assert kw["max_tokens"] >= 4000
