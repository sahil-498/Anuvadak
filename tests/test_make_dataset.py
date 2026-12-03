import json
import os
import time
from pathlib import Path
import pytest

from generator import make_dataset, split_dataset
from generator.make_dataset import (
    LLMProvider,
    GroqProvider,
    GeminiProvider,
    vary_spec,
    clean_prompt,
    request_user_prompt,
    hash_spec,
    CALL_SLEEP_SECONDS,
)
from generator.spec_schema import AppSpec
from scripts.audit_blueprints import audit_blueprint


def test_persistent_minute_limit_stops_after_bounded_retries(monkeypatch):
    import random

    class LimitedProvider(LLMProvider):
        name = "limited"
        calls = 0

        def generate(self, **kwargs):
            self.calls += 1
            if self.calls > 4:
                raise AssertionError("Rate-limit retry loop did not stop")
            raise RuntimeError("429 per minute; try again in 0")

    monkeypatch.setattr(make_dataset.time, "sleep", lambda duration: None)
    provider = LimitedProvider()
    prompt, _, reason = request_user_prompt([provider], "library", valid_spec, random.Random(1), set(), set(), [0])
    assert prompt is None
    assert reason == "api_error"
    assert provider.calls == 4

valid_spec = {
    "app_name": "TestApp",
    "theme": "midnight",
    "roles": ["admin", "user"],
    "entities": [
        {
            "name": "EntityOne",
            "fields": [
                {"name": "field_a", "type": "text", "required": True},
                {"name": "status", "type": "choice", "options": ["Active", "Inactive"], "required": True}
            ],
            "permissions": {"admin": "crud", "user": "r"}
        },
        {
            "name": "EntityTwo",
            "fields": [
                {"name": "field_b", "type": "text", "required": True},
                {"name": "parent", "type": "foreignkey", "to": "EntityOne", "required": True}
            ],
            "permissions": {"admin": "crud", "user": "r"}
        },
        {
            "name": "EntityThree",
            "fields": [
                {"name": "field_c", "type": "text", "required": True},
                {"name": "parent", "type": "foreignkey", "to": "EntityTwo", "required": True}
            ],
            "permissions": {"admin": "crud", "user": "r"}
        }
    ]
}


class FakeProvider(LLMProvider):
    def __init__(self, name: str, response: str | None = None):
        self.name = name
        self.response = response
        self.calls = []

    def generate(self, system: str, user: str, max_tokens: int = 300) -> str:
        self.calls.append({"system": system, "user": user, "max_tokens": max_tokens})
        if self.response is not None:
            return self.response
        if "detailed" in user.lower():
            return (
                "We need a comprehensive management system for our organization. "
                "The platform should track books, catalog items, and library members. "
                "Staff should be able to check out items, register returns, monitor due dates, "
                "and issue reminder notices to users while administrators manage user roles "
                "and permissions across departments."
            )
        if "specific roles" in user.lower():
            return (
                "Our library needs a software solution where the administrator manages books "
                "and catalogs, while regular members can browse inventory and checkout available titles."
            )
        return "A realistic management application for library members and book loans."


@pytest.fixture
def fake_blueprints(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    blueprints_dir = tmp_path / "blueprints"
    data_dir.mkdir(parents=True, exist_ok=True)
    blueprints_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(make_dataset, "_DATA", data_dir)
    monkeypatch.setattr(make_dataset, "_DATASET_FILE", data_dir / "dataset.jsonl")
    monkeypatch.setattr(make_dataset, "_BLUEPRINTS", blueprints_dir)
    monkeypatch.setattr(split_dataset, "_DATA", data_dir)
    monkeypatch.setattr(split_dataset, "_DATASET_FILE", data_dir / "dataset.jsonl")
    monkeypatch.setattr(split_dataset, "_TRAIN_FILE", data_dir / "train.jsonl")
    monkeypatch.setattr(split_dataset, "_TEST_FILE", data_dir / "test.jsonl")

    bp = {
        "id": "library",
        "aliases": ["library management", "book lending", "library catalog"],
        "spec": valid_spec,
    }
    (blueprints_dir / "library.json").write_text(json.dumps(bp), encoding="utf-8")
    return data_dir, blueprints_dir


def test_variation_foreignkey_integrity_and_audit():
    import random
    bp = {
        "id": "library",
        "aliases": ["library management", "book lending", "library catalog"],
        "spec": valid_spec,
    }
    rng = random.Random(42)
    seen_hashes = set()

    for _ in range(10):
        spec, theme, spec_h, drop_reason = vary_spec(bp, "library", rng, seen_hashes)
        if drop_reason:
            continue
        assert spec is not None
        assert 3 <= len(spec["entities"]) <= 5
        entity_names = {e["name"] for e in spec["entities"]}
        for ent in spec["entities"]:
            for f in ent["fields"]:
                if f.get("type") == "foreignkey":
                    assert f["to"] in entity_names

        # Validate with AppSpec
        AppSpec.model_validate(spec)

        # Audit
        wrapper = {"id": "library", "aliases": bp["aliases"], "spec": spec}
        issues = audit_blueprint(wrapper, "library", max_entities=5, allow_all_themes=True)
        assert issues == []


def test_same_seed_gives_same_variations():
    import random
    bp = {
        "id": "library",
        "aliases": ["library management", "book lending", "library catalog"],
        "spec": valid_spec,
    }
    spec1, theme1, h1, _ = vary_spec(bp, "library", random.Random(123), set())
    spec2, theme2, h2, _ = vary_spec(bp, "library", random.Random(123), set())
    assert spec1 == spec2
    assert theme1 == theme2
    assert h1 == h2


def test_duplicate_spec_and_duplicate_prompt_skipped(fake_blueprints, monkeypatch, capsys):
    monkeypatch.setattr(time, "sleep", lambda x: None)
    data_dir, bp_dir = fake_blueprints

    # Pre-populate dataset with a known spec and prompt
    known_prompt = "A simple request to manage library books and authors."
    h = hash_spec(valid_spec)
    row = {
        "prompt": known_prompt,
        "theme": "midnight",
        "domain": "library",
        "spec": valid_spec,
        "provider": "fake_1",
    }
    (data_dir / "dataset.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")

    # 1. Test duplicate spec is dropped
    import random
    bp = json.loads((bp_dir / "library.json").read_text())
    _, _, _, drop_reason = vary_spec(bp, "library", random.Random(1), {h})
    assert drop_reason == "duplicate_spec"

    # 2. Test duplicate prompt is dropped
    cleaned, drop_reason_p = clean_prompt(known_prompt, {known_prompt})
    assert drop_reason_p == "duplicate_prompt"
    assert cleaned is None


def test_bad_prompts_dropped(capsys):
    existing = set()
    # Too short (< 6 words)
    res, reason = clean_prompt("make me an app", existing)
    assert reason == "bad_prompt"
    assert res is None

    # Contains "json"
    res, reason = clean_prompt("I want an app that outputs json for users", existing)
    assert reason == "bad_prompt"
    assert res is None

    # Contains "schema"
    res, reason = clean_prompt("Please configure the database schema for our hospital", existing)
    assert reason == "bad_prompt"
    assert res is None

    # Quotes and thinking text stripping
    raw = '<think>I should write something nice</think>"A simple app for managing books and members."'
    res, reason = clean_prompt(raw, existing)
    assert reason is None
    assert res == "A simple app for managing books and members."


def test_daily_limit_rotates_and_all_exhausted(fake_blueprints, monkeypatch, capsys):
    monkeypatch.setattr(time, "sleep", lambda x: None)
    data_dir, bp_dir = fake_blueprints

    class DailyFailProvider(LLMProvider):
        def __init__(self, name):
            self.name = name

        def generate(self, system: str, user: str, max_tokens: int = 300) -> str:
            raise Exception("429 Too Many Requests: daily limit exceeded per day (TPD)")

    p1 = DailyFailProvider("groq_1")
    p2 = DailyFailProvider("groq_2")

    class Args:
        per_domain = 1
        max_rows = 1
        seed = 1

    make_dataset.main(Args(), provider_override=[p1, p2])
    out = capsys.readouterr().out
    assert "ALL EXHAUSTED" in out
    assert "Rows added: 0" in out


def test_gemini_used_after_groq_exhausted(fake_blueprints, monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda x: None)
    data_dir, bp_dir = fake_blueprints

    class DailyFailGroq(LLMProvider):
        def __init__(self, name):
            self.name = name

        def generate(self, system: str, user: str, max_tokens: int = 300) -> str:
            raise Exception("429 rate limit exceeded per day")

    groq_p = DailyFailGroq("groq_1")
    gemini_p = FakeProvider("gemini", "A realistic management application for library members and book loans.")

    class Args:
        per_domain = 1
        max_rows = 1
        seed = 1

    make_dataset.main(Args(), provider_override=[groq_p, gemini_p])
    lines = (data_dir / "dataset.jsonl").read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["provider"] == "gemini"
    assert row["blueprint_id"] == "library"


def test_per_minute_waits_and_retries(monkeypatch):
    sleep_calls = []
    monkeypatch.setattr(time, "sleep", lambda s: sleep_calls.append(s))

    class PerMinuteProvider(LLMProvider):
        def __init__(self):
            self.name = "groq_pm"
            self.calls = 0

        def generate(self, system: str, user: str, max_tokens: int = 300) -> str:
            self.calls += 1
            if self.calls == 1:
                raise Exception("429 Rate limit reached. Please try again in 5.5s. TPM limit")
            return "A realistic application for our team to manage records."

    provider = PerMinuteProvider()
    active_idx = [0]
    prompt, prov_name, reason = request_user_prompt(
        [provider], "library", valid_spec, make_dataset.random.Random(1), set(), set(), active_idx
    )
    assert reason is None
    assert prompt == "A realistic application for our team to manage records."
    assert provider.calls == 2
    # Check that 5.5 + 2.0 = 7.5s sleep was requested
    assert any(abs(s - 7.5) < 0.01 for s in sleep_calls)


def test_reasoning_effort_fallback_silent():
    class FakeGroqClient:
        def __init__(self):
            self.calls = []

        class Chat:
            def __init__(self, parent):
                self.parent = parent
                self.completions = self

            def create(self, **kwargs):
                self.parent.calls.append(kwargs)
                if "reasoning_effort" in kwargs:
                    raise Exception("BadRequestError: unrecognized request argument 'reasoning_effort'")
                return type("Resp", (), {"choices": [type("Choice", (), {"message": type("Msg", (), {"content": "App prompt for users and members"})})]})()

        def __init__(self):
            self.calls = []
            self.chat = self.Chat(self)

    client = FakeGroqClient()
    provider = GroqProvider("groq_1", api_key="dummy", model="openai/gpt-oss-20b", client_override=client)

    out = provider.generate("sys", "user")
    assert out == "App prompt for users and members"
    assert provider._send_reasoning_effort is False

    # Second call should not have reasoning_effort
    out2 = provider.generate("sys", "user")
    assert out2 == "App prompt for users and members"
    assert "reasoning_effort" not in client.calls[-1]


def test_resume_counts_and_max_rows(fake_blueprints, monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda x: None)
    data_dir, bp_dir = fake_blueprints

    # Write 2 initial rows
    with open(data_dir / "dataset.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"prompt": "Prompt 1 for library books.", "theme": "midnight", "domain": "library", "spec": valid_spec, "provider": "fake"}) + "\n")
        f.write(json.dumps({"prompt": "Prompt 2 for library books.", "theme": "midnight", "domain": "library", "spec": valid_spec, "provider": "fake"}) + "\n")

    provider = FakeProvider("fake", "Prompt 3 for library members and book loans.")

    class Args:
        per_domain = 3
        max_rows = 1
        seed = 42

    make_dataset.main(Args(), provider_override=[provider])
    lines = (data_dir / "dataset.jsonl").read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 3


def test_drop_reasons_printed_and_counted(fake_blueprints, monkeypatch, capsys):
    monkeypatch.setattr(time, "sleep", lambda x: None)
    data_dir, bp_dir = fake_blueprints

    # Provider returning short prompt -> bad_prompt
    provider = FakeProvider("fake", "too short")

    class Args:
        per_domain = 1
        max_rows = 1
        seed = 1

    make_dataset.main(Args(), provider_override=[provider])
    out = capsys.readouterr().out
    assert "[library] dropped: bad_prompt" in out
    assert "bad_prompt:" in out


def test_split_dataset(fake_blueprints):
    data_dir, bp_dir = fake_blueprints
    ds_file = data_dir / "dataset.jsonl"

    records = []
    for i in range(10):
        records.append({"domain": "domA", "id": i})
        records.append({"domain": "domB", "id": i})

    with open(ds_file, "w") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")

    split_dataset.main()

    train = [json.loads(x) for x in (data_dir / "train.jsonl").read_text().strip().split("\n") if x]
    test = [json.loads(x) for x in (data_dir / "test.jsonl").read_text().strip().split("\n") if x]

    test_ids = [f"{r['domain']}_{r['id']}" for r in test]
    train_ids = [f"{r['domain']}_{r['id']}" for r in train]

    assert set(test_ids).isdisjoint(set(train_ids))
    assert len(test) + len(train) == 20
    assert {record["domain"] for record in train} == {"domA", "domB"}


def test_truncated_prompt_rejected():
    existing = set()
    # Detailed style without ending punctuation -> rejected
    prompt_no_punct = "We need a comprehensive management system for our library with books and members"
    res, reason = clean_prompt(prompt_no_punct, existing, style="detailed")
    assert reason == "bad_prompt"
    assert res is None

    # Vague style without ending punctuation -> rejected
    res, reason = clean_prompt("A simple app to manage library records", existing, style="vague")
    assert reason == "bad_prompt"
    assert res is None

    # Specific roles without ending punctuation -> rejected
    roles_no_punct = "Our library needs a software solution where the administrator manages books and regular members checkout titles"
    res, reason = clean_prompt(roles_no_punct, existing, style="specific roles")
    assert reason == "bad_prompt"
    assert res is None

    # Casual with typos without ending punctuation -> accepted (exempt)
    casual_no_punct = "need a quick book and member loan management app for my team pls"
    res, reason = clean_prompt(casual_no_punct, existing, style="casual with typos")
    assert reason is None
    assert res == casual_no_punct

    # One-liner without ending punctuation -> accepted (exempt)
    oneliner_no_punct = "simple library inventory and borrowing tracking system"
    res, reason = clean_prompt(oneliner_no_punct, existing, style="one-liner")
    assert reason is None
    assert res == oneliner_no_punct

    # Allowed endings: . ! ? " ' )
    for ending in [".", "!", "?", '"', "'", ")"]:
        good_prompt = f"A simple app to manage books and members{ending}"
        res, reason = clean_prompt(good_prompt, existing, style="vague")
        assert reason is None
        assert res == good_prompt


def test_markdown_stripped():
    existing = set()
    # Bold ** and __ stripped, headings stripped, collapsed into plain paragraphs
    raw = (
        "## Library Management System\n\n"
        "We need a **modern** web application for our __library__ members. "
        "Staff should be able to issue book loans easily."
    )
    res, reason = clean_prompt(raw, existing, style="vague")
    assert reason is None
    assert "**" not in res
    assert "__" not in res
    assert "##" not in res
    assert "Library Management System\n\nWe need a modern web application for our library members." in res

    # Single bullet stripped and collapsed
    raw_bullet = (
        "We need an application for library management.\n"
        "- Librarians can issue book loans to members.\n"
        "It should be reliable and simple."
    )
    res, reason = clean_prompt(raw_bullet, existing, style="vague")
    assert reason is None
    assert "- " not in res
    assert res == "We need an application for library management. Librarians can issue book loans to members. It should be reliable and simple."

    # Mostly list-like outputs rejected
    bullet_list = "- Manage books.\n- Manage authors.\n- Manage loans.\n- Manage fines."
    res, reason = clean_prompt(bullet_list, existing, style="vague")
    assert reason == "bad_prompt"
    assert res is None

    numbered_list = "1. Books\n2. Members\n3. Loans"
    res, reason = clean_prompt(numbered_list, existing, style="vague")
    assert reason == "bad_prompt"
    assert res is None

    inline_list = "1. Book records. 2. Member records. 3. Loan records. 4. Return records."
    res, reason = clean_prompt(inline_list, existing, style="vague")
    assert reason == "bad_prompt"
    assert res is None


def test_word_limits_enforced_per_style():
    existing = set()

    # one-liner: 8-25 words (+ 30% tolerance: 5.6 to 32.5 -> 6 to 32 words)
    w5 = "one two three four five."
    w6 = "one two three four five six."
    w32 = " ".join(["word"] * 31) + " last."
    w33 = " ".join(["word"] * 32) + " last."
    assert clean_prompt(w5, existing, style="one-liner")[1] == "bad_prompt"
    assert clean_prompt(w6, existing, style="one-liner")[1] is None
    assert clean_prompt(w32, existing, style="one-liner")[1] is None
    assert clean_prompt(w33, existing, style="one-liner")[1] == "bad_prompt"

    # vague: 10-30 words (+ 30% tolerance: 7.0 to 39.0 -> 7 to 39 words)
    w6 = "one two three four five six."
    w7 = "one two three four five six seven."
    w39 = " ".join(["word"] * 38) + " last."
    w40 = " ".join(["word"] * 39) + " last."
    assert clean_prompt(w6, existing, style="vague")[1] == "bad_prompt"
    assert clean_prompt(w7, existing, style="vague")[1] is None
    assert clean_prompt(w39, existing, style="vague")[1] is None
    assert clean_prompt(w40, existing, style="vague")[1] == "bad_prompt"

    # detailed: 40-90 words (+ 30% tolerance: 28.0 to 117.0 -> 28 to 117 words)
    w27 = " ".join(["word"] * 26) + " last."
    w28 = " ".join(["word"] * 27) + " last."
    w117 = " ".join(["word"] * 116) + " last."
    w118 = " ".join(["word"] * 117) + " last."
    assert clean_prompt(w27, existing, style="detailed")[1] == "bad_prompt"
    assert clean_prompt(w28, existing, style="detailed")[1] is None
    assert clean_prompt(w117, existing, style="detailed")[1] is None
    assert clean_prompt(w118, existing, style="detailed")[1] == "bad_prompt"

    # casual: 12-50 words (+ 30% tolerance: 8.4 to 65.0 -> 9 to 65 words)
    w8 = "one two three four five six seven eight."
    w9 = "one two three four five six seven eight nine."
    w65 = " ".join(["word"] * 64) + " last."
    w66 = " ".join(["word"] * 65) + " last."
    assert clean_prompt(w8, existing, style="casual")[1] == "bad_prompt"
    assert clean_prompt(w9, existing, style="casual")[1] is None
    assert clean_prompt(w65, existing, style="casual")[1] is None
    assert clean_prompt(w66, existing, style="casual")[1] == "bad_prompt"

    # specific roles: 25-70 words (+ 30% tolerance: 17.5 to 91.0 -> 18 to 91 words)
    w17 = " ".join(["word"] * 16) + " last."
    w18 = " ".join(["word"] * 17) + " last."
    w91 = " ".join(["word"] * 90) + " last."
    w92 = " ".join(["word"] * 91) + " last."
    assert clean_prompt(w17, existing, style="specific roles")[1] == "bad_prompt"
    assert clean_prompt(w18, existing, style="specific roles")[1] is None
    assert clean_prompt(w91, existing, style="specific roles")[1] is None
    assert clean_prompt(w92, existing, style="specific roles")[1] == "bad_prompt"


def test_plain_good_prompt_accepted():
    existing = set()
    good = "A simple management application for library members and book loans."
    res, reason = clean_prompt(good, existing, style="vague")
    assert reason is None
    assert res == good


def test_system_prompt_instruction_and_max_tokens():
    provider = FakeProvider("fake")
    active_idx = [0]
    rng = make_dataset.random.Random(42)

    # Detailed style: max_tokens must be 400, system prompt must state "stay under 90 words"
    request_user_prompt(
        [provider], "library", valid_spec, rng, set(), set(), active_idx, style="detailed"
    )
    last_call = provider.calls[-1]
    assert last_call["max_tokens"] == 400
    assert "Write plain text only, no markdown, no lists, finish your sentences, stay under 90 words." in last_call["system"]

    # Non-detailed style: max_tokens must be 300, system prompt matches style max_words
    request_user_prompt(
        [provider], "library", valid_spec, rng, set(), set(), active_idx, style="one-liner"
    )
    last_call = provider.calls[-1]
    assert last_call["max_tokens"] == 300
    assert "Write plain text only, no markdown, no lists, finish your sentences, stay under 25 words." in last_call["system"]


def test_dataset_uses_classifier_domain_for_registered_second_blueprint_and_skips_unmodeled(fake_blueprints, monkeypatch, capsys):
    data_dir, bp_dir = fake_blueprints
    monkeypatch.setattr(time, "sleep", lambda _: None)
    monkeypatch.setitem(make_dataset.BLUEPRINT_REGISTRY, "library_circulation", "library")
    original = json.loads((bp_dir / "library.json").read_text(encoding="utf8"))
    (bp_dir / "library.json").unlink()
    original["id"] = "library_circulation"
    (bp_dir / "library_circulation.json").write_text(json.dumps(original), encoding="utf8")
    maintenance = {"id": "equipment_maintenance", "aliases": [], "spec": valid_spec}
    (bp_dir / "equipment_maintenance.json").write_text(json.dumps(maintenance), encoding="utf8")
    class Args:
        per_domain = 1
        max_rows = 1
        seed = 1
    make_dataset.main(Args(), provider_override=[FakeProvider("fake", "A realistic management application for library members and book loans.")])
    rows = [json.loads(line) for line in (data_dir / "dataset.jsonl").read_text(encoding="utf8").splitlines()]
    assert len(rows) == 1 and rows[0]["domain"] == "library"
    assert rows[0]["blueprint_id"] == "library_circulation"
    assert "equipment_maintenance] skipped: unregistered or unmodeled" in capsys.readouterr().out
