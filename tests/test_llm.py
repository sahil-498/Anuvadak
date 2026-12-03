"""
tests/test_llm.py
-----------------
Tests for generator/llm.py:
- cache hit
- blueprint path makes zero provider calls
- patch path sends only the compact summary and applies ops
- full path retries on invalid output and writes a candidate file
- low-confidence routing
- fallback to TfidfFallback when the classifier is not ready
- patch failure falls back to full spec
- stats line written
- SpecError when all fail
"""

from __future__ import annotations

import copy
import json
import pathlib
import pytest

from generator.llm import generate_spec, SpecError, WrappedGroqProvider, WrappedGeminiProvider
from generator.make_dataset import LLMProvider
from generator.spec_schema import AppSpec, BlueprintWrapper
from generator.engine import summarize


@pytest.fixture(autouse=True)
def isolate_default_runtime_paths(tmp_path, monkeypatch):
    """Tests omitting a path must never write workspace runtime artifacts."""
    from generator import llm
    monkeypatch.setattr(llm, '_DEFAULT_CACHE_DIR', tmp_path / 'default-cache')
    monkeypatch.setattr(llm, '_DEFAULT_CANDIDATES_DIR', tmp_path / 'default-candidates')
    monkeypatch.setattr(llm, '_DEFAULT_STATS_FILE', tmp_path / 'default-stats.jsonl')


@pytest.mark.parametrize("prompt,theme", [("", "midnight"), ("   ", "midnight"), ("library", "bad")])
def test_invalid_input_never_calls_provider(tmp_path, prompt, theme):
    provider = FakeProvider()
    with pytest.raises(SpecError):
        generate_spec(prompt, theme, providers=[provider], cache_dir=tmp_path)
    assert provider.calls == []


def test_field_only_ner_concepts_are_used():
    from generator.llm import _get_uncovered_terms
    terms = _get_uncovered_terms("Please track expiration date.", None, [], ["expiration date"])
    assert terms == ["expiration", "date", "expiration date"]
    assert terms.count("expiration date") == 1


def test_full_retry_counts_all_tokens(tmp_path, valid_spec_dict):
    provider = FakeProvider(responses=['{}', json.dumps(valid_spec_dict)], tokens=100)
    _, info = generate_spec("custom app", "midnight", nlp=FakeNLP(ready=False), providers=[provider],
                            blueprints={}, cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats.jsonl",
                            candidates_dir=tmp_path / "candidates")
    assert info["total_tokens"] == 200


def test_stage_timing_records_retries_without_prompt_data(tmp_path, valid_spec_dict):
    from generator.timing import collect_timings
    provider = FakeProvider(responses=['{}', json.dumps(valid_spec_dict)], tokens=10)
    with collect_timings() as timings:
        _, info = generate_spec('custom app', 'midnight', nlp=FakeNLP(ready=False), providers=[provider],
                                blueprints={}, cache_dir=tmp_path / 'cache', stats_file=tmp_path / 'stats.jsonl',
                                candidates_dir=tmp_path / 'candidates')
    assert info['validation_retry_count'] == 1
    assert all(key in timings and timings[key] >= 0 for key in ('preparation_seconds', 'provider_seconds', 'validation_seconds'))
    assert 'custom app' not in json.dumps(timings)


def test_stats_size_cap_preserves_existing_file(tmp_path, monkeypatch):
    from generator import llm
    stats = tmp_path / 'stats.jsonl'
    monkeypatch.setattr(llm, '_MAX_STATS_BYTES', 1024)
    for _ in range(30):
        llm._append_stats(stats, {'source': 'test'})
    assert stats.stat().st_size <= 1024
    before = stats.read_bytes()
    monkeypatch.setattr(llm, '_MAX_STATS_BYTES', 1)
    llm._append_stats(stats, {'source': 'test'})
    assert stats.read_bytes() == before


def test_required_field_retries_contradictory_provider_output(tmp_path, valid_spec_dict):
    good = copy.deepcopy(valid_spec_dict)
    good['entities'][0]['fields'].append({'name': 'shelf_code', 'type': 'text', 'required': True})
    bad = copy.deepcopy(valid_spec_dict)
    bad['entities'][1]['fields'].append({'name': 'shelf_code', 'type': 'text', 'required': True})
    provider = FakeProvider(responses=[json.dumps(bad), json.dumps(good)])
    result, info = generate_spec('Book requires shelf_code.', 'midnight', nlp=FakeNLP(ready=False),
                                 providers=[provider], blueprints={}, cache_dir=tmp_path / 'cache',
                                 stats_file=tmp_path / 'stats', candidates_dir=tmp_path / 'candidates')
    assert info['validation_retry_count'] == 1
    assert any(field.name == 'shelf_code' and field.required for field in result.entities[0].fields)


def test_contradictory_cached_spec_is_preserved_and_revalidated(tmp_path, valid_spec_dict):
    import hashlib
    from generator.llm import _CACHE_VERSION
    prompt = 'Book requires shelf_code.'
    cache = tmp_path / 'cache'
    cache.mkdir()
    key = hashlib.sha256(json.dumps([prompt, 'midnight'], ensure_ascii=False).encode()).hexdigest()
    previous = json.dumps({'version': _CACHE_VERSION, 'spec': valid_spec_dict, 'access_requirements': []}).encode()
    (cache / f'{key}.json').write_bytes(previous)
    good = copy.deepcopy(valid_spec_dict)
    good['entities'][0]['fields'].append({'name': 'shelf_code', 'type': 'text', 'required': True})
    provider = FakeProvider(responses=[json.dumps(good)])
    args = dict(prompt=prompt, theme='midnight', nlp=FakeNLP(ready=False), providers=[provider], blueprints={},
                cache_dir=cache, stats_file=tmp_path / 'stats', candidates_dir=tmp_path / 'candidates')
    assert generate_spec(**args)[1]['source'] == 'groq'
    assert any(path.read_bytes() == previous for path in cache.glob(f'{key}.previous-*.json'))
    assert generate_spec(**args)[1]['source'] == 'cache'


def test_patch_on_wrong_entity_cannot_satisfy_required_field(tmp_path, valid_spec_dict, sample_blueprints):
    wrong_patch = {'ops': [{'op': 'add_field', 'entity': 'Loan',
                           'field': {'name': 'shelf_code', 'type': 'text', 'required': True}}]}
    correct = copy.deepcopy(valid_spec_dict)
    correct['entities'][0]['fields'].append({'name': 'shelf_code', 'type': 'text', 'required': True})
    provider = FakeProvider(responses=[json.dumps(wrong_patch), json.dumps(correct)])
    result, info = generate_spec('Book requires shelf_code.', 'midnight', nlp=FakeNLP(confidence=0.6),
        providers=[provider], blueprints=sample_blueprints, cache_dir=tmp_path / 'cache',
        stats_file=tmp_path / 'stats', candidates_dir=tmp_path / 'candidates')
    assert info['source'] == 'groq' and len(provider.calls) == 2
    assert any(field.name == 'shelf_code' for field in result.entities[0].fields)


def test_provider_failure_is_logged(tmp_path):
    provider = FakeProvider(responses=[RuntimeError("unavailable")])
    stats = tmp_path / "stats.jsonl"
    with pytest.raises(SpecError):
        generate_spec("custom app", "midnight", nlp=FakeNLP(ready=False), providers=[provider], blueprints={},
                      cache_dir=tmp_path / "cache", stats_file=stats, candidates_dir=tmp_path / "candidates")
    assert json.loads(stats.read_text())["source"] == "failed"


def test_malformed_patch_falls_back_to_full_spec(tmp_path, sample_blueprints, valid_spec_dict):
    provider = FakeProvider(responses=['{}', json.dumps(valid_spec_dict)], tokens=100)
    _, info = generate_spec("library", "midnight", nlp=FakeNLP(confidence=0.6), providers=[provider],
                            blueprints=sample_blueprints, cache_dir=tmp_path / "cache",
                            stats_file=tmp_path / "stats.jsonl", candidates_dir=tmp_path / "candidates")
    assert info["source"] == "groq"
    assert info["total_tokens"] == 200


# ---------------------------------------------------------------------------
# Test Helpers / Fakes
# ---------------------------------------------------------------------------

class FakeNLP:
    """Fake classifier and extractor."""
    def __init__(
        self,
        domain: str = "library",
        confidence: float = 0.90,
        entities: dict[str, list[str]] | None = None,
        ready: bool = True,
    ) -> None:
        self.domain = domain
        self.confidence = confidence
        self.extracted = entities or {"ENTITY": [], "ROLE": [], "FIELD": []}
        self.ready = ready
        self.ner_ready = ready

    def classify(self, prompt: str) -> tuple[str | None, float]:
        if not self.ready:
            return None, 0.0
        return self.domain, self.confidence

    def extract(self, prompt: str) -> dict[str, list[str]]:
        return self.extracted


class FakeProvider(LLMProvider):
    """Fake LLM provider tracking calls and returning canned responses."""
    def __init__(
        self,
        name: str = "fake_groq",
        responses: list[Any] | None = None,
        tokens: int | None = None,
        model: str = "",
    ) -> None:
        self.name = name
        self.responses: list[Any] = list(responses) if responses is not None else []
        self.calls: list[dict[str, Any]] = []
        self.last_tokens: int | None = tokens
        self.tokens: int | None = tokens
        self.model = model

    def generate(
        self,
        system: str,
        user: str,
        max_tokens: int = 4000,
        messages: list[dict[str, str]] | None = None,
        model: str | None = None,
        **kwargs: Any,
    ) -> str:
        used_model = model or self.model
        self.last_tokens = self.tokens
        self.calls.append({
            "system": system,
            "user": user,
            "max_tokens": max_tokens,
            "messages": messages,
            "model": used_model,
        })
        if self.responses:
            resp = self.responses.pop(0)
            if isinstance(resp, Exception):
                raise resp
            return resp
        return "{}"


@pytest.fixture
def valid_spec_dict() -> dict:
    return {
        "app_name": "LibraryApp",
        "theme": "midnight",
        "roles": ["admin", "member"],
        "entities": [
            {
                "name": "Book",
                "fields": [
                    {"name": "title", "type": "text", "required": True},
                    {
                        "name": "status",
                        "type": "choice",
                        "options": ["Available", "Loaned"],
                        "required": True,
                    },
                ],
                "permissions": {"admin": "crud", "member": "r"},
            },
            {
                "name": "Loan",
                "fields": [
                    {"name": "book", "type": "foreignkey", "to": "Book", "required": True},
                    {"name": "due_date", "type": "date", "required": True},
                ],
                "permissions": {"admin": "crud", "member": "r"},
            },
        ],
    }


@pytest.fixture
def sample_blueprints(valid_spec_dict) -> dict[str, BlueprintWrapper]:
    spec = AppSpec.model_validate(valid_spec_dict)
    wrapper = BlueprintWrapper(
        id="library",
        aliases=["library management", "book lending", "library catalog"],
        spec=spec,
    )
    return {"library": wrapper}


@pytest.fixture
def gym_spec_dict() -> dict:
    return {
        "app_name": "GymManager",
        "theme": "midnight",
        "roles": ["trainer", "member", "admin"],
        "entities": [
            {
                "name": "Member",
                "fields": [
                    {"name": "first_name", "type": "text", "required": True},
                    {"name": "email", "type": "text", "required": False},
                ],
                "permissions": {"trainer": "crud", "member": "r", "admin": "r"},
            },
            {
                "name": "Trainer",
                "fields": [
                    {"name": "first_name", "type": "text", "required": True},
                    {"name": "specialty", "type": "text", "required": False},
                ],
                "permissions": {"trainer": "crud", "member": "r", "admin": "r"},
            },
        ],
    }


@pytest.fixture
def multi_blueprints(valid_spec_dict, gym_spec_dict) -> dict[str, BlueprintWrapper]:
    lib_spec = AppSpec.model_validate(valid_spec_dict)
    lib_wrapper = BlueprintWrapper(
        id="library",
        aliases=["library management", "book lending", "library catalog"],
        spec=lib_spec,
    )
    gym_spec = AppSpec.model_validate(gym_spec_dict)
    gym_wrapper = BlueprintWrapper(
        id="gym",
        aliases=["gym management", "fitness center", "membership tracker", "workout planner"],
        spec=gym_spec,
    )
    wh_dict = copy.deepcopy(valid_spec_dict)
    wh_dict["app_name"] = "WarehouseManager"
    wh_spec = AppSpec.model_validate(wh_dict)
    wh_wrapper = BlueprintWrapper(
        id="warehouse",
        aliases=["warehouse storage", "inventory stock"],
        spec=wh_spec,
    )
    return {"library": lib_wrapper, "gym": gym_wrapper, "warehouse": wh_wrapper}



# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_cache_hit(tmp_path: pathlib.Path, sample_blueprints: dict[str, BlueprintWrapper]):
    """Disk cache in .cache/specs keyed by sha256 of prompt+theme; a hit returns source 'cache'."""
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"
    prompt = "I need a library system for cataloging books"
    theme = "midnight"

    nlp = FakeNLP(domain="library", confidence=0.95)
    provider = FakeProvider("groq_1")

    # 1. First call creates the cache entry
    spec1, info1 = generate_spec(
        prompt=prompt,
        theme=theme,
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=cache_dir,
        stats_file=stats_file,
    )
    assert info1["source"] == "blueprint"
    assert isinstance(spec1, AppSpec)

    # 2. Second call must be a cache hit
    provider_calls_before = len(provider.calls)
    spec2, info2 = generate_spec(
        prompt=prompt,
        theme=theme,
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=cache_dir,
        stats_file=stats_file,
    )
    assert info2["source"] == "cache"
    assert len(provider.calls) == provider_calls_before  # Zero additional calls
    assert spec2.app_name == spec1.app_name
    assert spec2.theme == "midnight"


def test_blueprint_path_makes_zero_provider_calls(
    tmp_path: pathlib.Path,
    sample_blueprints: dict[str, BlueprintWrapper],
):
    """High confidence and <= 1 uncovered concept selects blueprint with zero provider calls."""
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"
    nlp = FakeNLP(
        domain="library",
        confidence=0.85,
        entities={"ENTITY": ["book"], "ROLE": [], "FIELD": []},
    )
    provider = FakeProvider("groq_1")

    spec, info = generate_spec(
        prompt="A book management app",
        theme="ocean",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=cache_dir,
        stats_file=stats_file,
    )

    assert info["source"] == "blueprint"
    assert len(provider.calls) == 0
    assert spec.theme == "ocean"
    assert spec.app_name == "LibraryApp"


def test_patch_path_sends_compact_summary_and_applies_ops(
    tmp_path: pathlib.Path,
    sample_blueprints: dict[str, BlueprintWrapper],
):
    """Patch path sends only summarize(blueprint) + request + uncovered and applies returned ops."""
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"
    nlp = FakeNLP(
        domain="library",
        confidence=0.65,  # >= LOW (0.30) and < HIGH (0.80)
        entities={"ENTITY": ["magazine"], "ROLE": ["curator"], "FIELD": ["issn"]},
    )

    patch_ops_response = json.dumps({
        "ops": [
            {"op": "add_role", "role": "curator"},
            {"op": "rename_app", "new_name": "CuratedLibrary"},
        ]
    })
    provider = FakeProvider("groq_1", responses=[patch_ops_response])

    spec, info = generate_spec(
        prompt="Library system with magazine tracking and curator role",
        theme="forest",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=cache_dir,
        stats_file=stats_file,
    )

    assert info["source"] == "blueprint+patch"
    assert len(provider.calls) == 1
    call = provider.calls[0]

    # Verify compact summary was sent instead of raw JSON spec
    expected_summary = summarize(sample_blueprints["library"].spec.model_dump())
    assert expected_summary in call["user"]
    assert '"entities":' not in call["user"]
    assert "curator" in call["user"] or "magazine" in call["user"]

    # Verify ops were applied
    assert "curator" in spec.roles
    assert spec.app_name == "CuratedLibrary"
    assert spec.theme == "forest"


def test_full_path_retries_on_invalid_output_and_writes_candidate(
    tmp_path: pathlib.Path,
    valid_spec_dict: dict,
    sample_blueprints: dict[str, BlueprintWrapper],
):
    """Full path feeds back validation errors on retry and saves accepted candidate file."""
    cache_dir = tmp_path / "cache"
    candidates_dir = tmp_path / "candidates"
    stats_file = tmp_path / "stats.jsonl"

    nlp = FakeNLP(domain="library", confidence=0.20)  # < LOW (0.30)

    # Attempt 1 returns invalid spec (missing entities and roles)
    invalid_response = json.dumps({"app_name": "broken"})
    # Attempt 2 returns valid spec
    valid_custom_spec = copy.deepcopy(valid_spec_dict)
    valid_custom_spec["app_name"] = "GeneratedApp"
    valid_response = json.dumps(valid_custom_spec)

    provider = FakeProvider("groq_1", responses=[invalid_response, valid_response])

    spec, info = generate_spec(
        prompt="Something completely outside existing blueprints",
        theme="brutalist",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=cache_dir,
        candidates_dir=candidates_dir,
        stats_file=stats_file,
    )

    assert info["source"] == "groq"
    assert len(provider.calls) == 2
    # Verify feedback was sent on second attempt
    retry_user_prompt = provider.calls[1]["user"]
    assert "The previous attempt failed validation with these errors:" in retry_user_prompt

    # Verify spec attributes
    assert spec.app_name == "GeneratedApp"
    assert spec.theme == "brutalist"

    # Verify candidate file was saved as BlueprintWrapper
    candidate_files = list(candidates_dir.glob("*.json"))
    assert len(candidate_files) == 1
    cand_data = json.loads(candidate_files[0].read_text(encoding="utf-8"))
    cand_wrapper = BlueprintWrapper.model_validate(cand_data)
    assert cand_wrapper.spec.app_name == "GeneratedApp"
    assert cand_wrapper.spec.theme == "brutalist"


def test_low_confidence_routing(
    tmp_path: pathlib.Path,
    valid_spec_dict: dict,
    sample_blueprints: dict[str, BlueprintWrapper],
):
    """Confidence < LOW_THRESHOLD routes directly to full spec ('groq')."""
    nlp = FakeNLP(domain="library", confidence=0.15)
    valid_resp = json.dumps(valid_spec_dict)
    provider = FakeProvider("groq_1", responses=[valid_resp])

    spec, info = generate_spec(
        prompt="Unusual application",
        theme="midnight",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=tmp_path / "cache",
        stats_file=tmp_path / "stats.jsonl",
        candidates_dir=tmp_path / "candidates",
    )

    assert info["source"] == "groq"
    assert len(provider.calls) == 1


def test_fallback_to_tfidf_when_classifier_not_ready(
    tmp_path: pathlib.Path,
    sample_blueprints: dict[str, BlueprintWrapper],
):
    """When classifier is not ready, TfidfFallback is used."""
    nlp = FakeNLP(ready=False)  # unready classifier
    provider = FakeProvider("groq_1")

    # Prompt clearly matching the library blueprint
    spec, info = generate_spec(
        prompt="library management and book cataloging",
        theme="midnight",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=tmp_path / "cache",
        stats_file=tmp_path / "stats.jsonl",
    )

    assert info["confidence"] is not None
    assert info["confidence"] > 0.0
    assert spec.app_name == "LibraryApp"


def test_patch_failure_falls_back_to_full_spec(
    tmp_path: pathlib.Path,
    valid_spec_dict: dict,
    sample_blueprints: dict[str, BlueprintWrapper],
):
    """If patch output fails validation, fall back to full spec path once."""
    nlp = FakeNLP(domain="library", confidence=0.60)  # triggers patch path

    # 1. Patch call returns broken ops that result in validation error or corrupt data
    invalid_patch = "{ broken json"
    # 2. Fallback full spec call returns valid spec
    valid_resp = json.dumps(valid_spec_dict)

    provider = FakeProvider("groq_1", responses=[invalid_patch, valid_resp])

    spec, info = generate_spec(
        prompt="Library app with invalid patch ops",
        theme="light-clean",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=tmp_path / "cache",
        stats_file=tmp_path / "stats.jsonl",
        candidates_dir=tmp_path / "candidates",
    )

    assert info["source"] == "groq"
    assert len(provider.calls) == 2
    assert spec.theme == "light-clean"


def test_stats_line_written(
    tmp_path: pathlib.Path,
    sample_blueprints: dict[str, BlueprintWrapper],
):
    """Every request writes a formatted JSON line to stats.jsonl."""
    stats_file = tmp_path / "data" / "stats.jsonl"
    nlp = FakeNLP(domain="library", confidence=0.92)
    provider = FakeProvider("groq_1")

    generate_spec(
        prompt="Book tracker",
        theme="midnight",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=tmp_path / "cache",
        stats_file=stats_file,
    )

    assert stats_file.exists()
    lines = [json.loads(line) for line in stats_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1
    stat = lines[0]
    assert "timestamp" in stat
    assert stat["source"] == "blueprint"
    assert pytest.approx(stat["confidence"]) == 0.92
    assert stat["uncovered_count"] == 0
    assert "latency" in stat


def test_spec_error_when_all_fail(
    tmp_path: pathlib.Path,
    sample_blueprints: dict[str, BlueprintWrapper],
):
    """Raise SpecError when all attempts fail."""
    nlp = FakeNLP(domain="library", confidence=0.10)  # full spec path
    # Provider returns 3 invalid responses
    provider = FakeProvider("groq_1", responses=["bad 1", "bad 2", "bad 3"])

    with pytest.raises(SpecError) as exc_info:
        generate_spec(
            prompt="broken app prompt",
            theme="midnight",
            nlp=nlp,
            providers=[provider],
            blueprints=sample_blueprints,
            cache_dir=tmp_path / "cache",
            stats_file=tmp_path / "stats.jsonl",
            candidates_dir=tmp_path / "candidates",
        )

    assert "Full spec generation failed" in str(exc_info.value)


def test_cafe_shop_prompt_routes_to_blueprint_patch_with_gym_base(
    tmp_path: pathlib.Path,
    multi_blueprints: dict[str, BlueprintWrapper],
):
    """The cafe/shop prompt routes to blueprint+patch with the gym base when classifier says warehouse at 0.13 and TF-IDF says gym."""
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"
    prompt = "gym app with a cafe, a shop and inventory tracking"
    nlp = FakeNLP(domain="warehouse", confidence=0.13, entities={"ENTITY": [], "ROLE": [], "FIELD": []})

    patch_ops_resp = json.dumps({
        "ops": [
            {
                "op": "add_entity",
                "entity": {
                    "name": "CafeItem",
                    "fields": [{"name": "name", "type": "text", "required": True}],
                    "permissions": {"admin": "crud", "member": "r"},
                },
            }
        ]
    })
    provider = FakeProvider("groq_1", responses=[patch_ops_resp], tokens=150)

    spec, info = generate_spec(
        prompt=prompt,
        theme="midnight",
        nlp=nlp,
        providers=[provider],
        blueprints=multi_blueprints,
        cache_dir=cache_dir,
        stats_file=stats_file,
    )

    assert info["source"] == "blueprint+patch"
    assert len(provider.calls) == 1
    call_user = provider.calls[0]["user"]
    # Verify the patch base chosen was gym (Member entity / Trainer entity in summary)
    assert "Member:" in call_user or "Trainer:" in call_user
    assert "Book:" not in call_user
    # Uncovered concepts cafe and shop should be passed
    assert "cafe" in call_user
    assert "shop" in call_user
    assert spec.theme == "midnight"
    assert any(e.name == "CafeItem" for e in spec.entities)


def test_cafe_shop_prompt_with_real_blueprints(
    tmp_path: pathlib.Path,
):
    """The cafe/shop prompt routes to blueprint+patch with gym base against real blueprints."""
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"
    prompt = "gym app with a cafe, a shop and inventory tracking"
    nlp = FakeNLP(domain="warehouse", confidence=0.129, entities={"ENTITY": [], "ROLE": [], "FIELD": []})

    patch_ops_resp = json.dumps({
        "ops": [
            {
                "op": "add_entity",
                "entity": {
                    "name": "CafeItem",
                    "fields": [{"name": "name", "type": "text", "required": True}],
                    "permissions": {"admin": "crud", "member": "r"},
                },
            }
        ]
    })
    provider = FakeProvider("groq_1", responses=[patch_ops_resp], tokens=150)

    spec, info = generate_spec(
        prompt=prompt,
        theme="forest",
        nlp=nlp,
        providers=[provider],
        blueprints=None,  # loads real blueprints
        cache_dir=cache_dir,
        stats_file=stats_file,
    )

    assert info["source"] == "blueprint+patch"
    assert len(provider.calls) == 1
    call_user = provider.calls[0]["user"]
    assert "Member:" in call_user
    assert "cafe" in call_user or "shop" in call_user
    assert spec.theme == "forest"


def test_cafe_shop_prompt_uncovered_fallback_when_tfidf_below_min(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    valid_spec_dict: dict,
):
    """A low similarity cannot bypass the configured retrieval minimum."""
    monkeypatch.setenv("TFIDF_MIN", "0.50")
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"
    prompt = "gym app with a cafe, a shop and inventory tracking"
    nlp = FakeNLP(domain="warehouse", confidence=0.129, entities={"ENTITY": [], "ROLE": [], "FIELD": []})

    patch_ops_resp = json.dumps({
        "ops": [
            {
                "op": "add_entity",
                "entity": {
                    "name": "ShopItem",
                    "fields": [{"name": "name", "type": "text", "required": True}],
                    "permissions": {"admin": "crud", "member": "r"},
                },
            }
        ]
    })
    provider = FakeProvider("groq_1", responses=[json.dumps(valid_spec_dict)], tokens=150)

    spec, info = generate_spec(
        prompt=prompt,
        theme="forest",
        nlp=nlp,
        providers=[provider],
        blueprints=None,
        cache_dir=cache_dir,
        stats_file=stats_file,
        candidates_dir=tmp_path / "candidates",
    )

    assert info["source"] == "groq"
    assert len(provider.calls) == 1
    assert "Blueprint summary:" not in provider.calls[0]["user"]


def test_unknown_farm_prompt_routes_to_full(
    tmp_path: pathlib.Path,
    valid_spec_dict: dict,
    multi_blueprints: dict[str, BlueprintWrapper],
):
    """Unknown farm prompt routes to full spec ('groq') when neither classifier nor TF-IDF match."""
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"
    candidates_dir = tmp_path / "candidates"
    prompt = "farm tractor crop livestock harvest silo monitoring"
    nlp = FakeNLP(domain="warehouse", confidence=0.10)  # < LOW_THRESHOLD

    farm_spec = copy.deepcopy(valid_spec_dict)
    farm_spec["app_name"] = "FarmApp"
    provider = FakeProvider("groq_1", responses=[json.dumps(farm_spec)], tokens=320)

    spec, info = generate_spec(
        prompt=prompt,
        theme="forest",
        nlp=nlp,
        providers=[provider],
        blueprints=multi_blueprints,
        cache_dir=cache_dir,
        stats_file=stats_file,
        candidates_dir=candidates_dir,
    )

    assert info["source"] == "groq"
    assert len(provider.calls) == 1
    assert spec.app_name == "FarmApp"
    assert spec.theme == "forest"


def test_clean_gym_prompt_stays_blueprint(
    tmp_path: pathlib.Path,
    multi_blueprints: dict[str, BlueprintWrapper],
):
    """Clean gym prompt with high confidence stays blueprint with zero provider calls."""
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"
    prompt = "gym management app with members and trainers"
    nlp = FakeNLP(domain="gym", confidence=0.90, entities={"ENTITY": [], "ROLE": [], "FIELD": []})
    provider = FakeProvider("groq_1")  # No canned responses -> fails if called

    spec, info = generate_spec(
        prompt=prompt,
        theme="midnight",
        nlp=nlp,
        providers=[provider],
        blueprints=multi_blueprints,
        cache_dir=cache_dir,
        stats_file=stats_file,
    )

    assert info["source"] == "blueprint"
    assert len(provider.calls) == 0
    assert info["uncovered_count"] == 0
    assert spec.app_name == "GymManager"


def test_uncovered_fallback_finds_cafe_and_shop(
    tmp_path: pathlib.Path,
    multi_blueprints: dict[str, BlueprintWrapper],
):
    """When NER yields no entities, uncovered fallback derives concepts from prompt and finds cafe and shop."""
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"
    prompt = "gym app with a cafe and a shop"
    nlp = FakeNLP(domain="gym", confidence=0.70, entities={"ENTITY": [], "ROLE": [], "FIELD": []})
    ops = [
        {
            "op": "add_entity",
            "entity": {
                "name": name,
                "fields": [{"name": "name", "type": "text", "required": True}],
                "permissions": {"admin": "crud", "member": "r"},
            },
        }
        for name in ("Cafe", "Shop")
    ]
    provider = FakeProvider("groq_1", responses=[json.dumps({"ops": ops})])

    spec, info = generate_spec(
        prompt=prompt,
        theme="ocean",
        nlp=nlp,
        providers=[provider],
        blueprints=multi_blueprints,
        cache_dir=cache_dir,
        stats_file=stats_file,
        candidates_dir=tmp_path / "candidates",
    )

    assert info["uncovered_count"] == 2
    assert info["source"] == "blueprint+patch"
    assert len(provider.calls) == 1
    call_user = provider.calls[0]["user"]
    assert "cafe" in call_user
    assert "shop" in call_user
    original_entities = multi_blueprints["gym"].spec.entities
    assert spec.entities[:len(original_entities)] == original_entities
    assert [entity.name for entity in spec.entities] == [entity.name for entity in original_entities] + ["Cafe", "Shop"]


def test_token_usage_is_recorded(
    tmp_path: pathlib.Path,
    multi_blueprints: dict[str, BlueprintWrapper],
):
    """Token usage is recorded in info and stats for provider calls, including wrapped Groq and Gemini providers."""
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"
    prompt = "gym app with custom cafe"
    nlp = FakeNLP(domain="gym", confidence=0.60, entities={"ENTITY": ["cafe"]})
    ops = [{
        "op": "add_entity",
        "entity": {
            "name": "Cafe",
            "fields": [{"name": "name", "type": "text", "required": True}],
            "permissions": {"admin": "crud", "member": "r"},
        },
    }]
    provider = FakeProvider("groq_1", responses=[json.dumps({"ops": ops})], tokens=188)

    spec, info = generate_spec(
        prompt=prompt,
        theme="midnight",
        nlp=nlp,
        providers=[provider],
        blueprints=multi_blueprints,
        cache_dir=cache_dir,
        stats_file=stats_file,
        candidates_dir=tmp_path / "candidates",
    )

    assert info["source"] == "blueprint+patch"
    assert len(provider.calls) == 1
    assert "Cafe" in {entity.name for entity in spec.entities}
    assert info["total_tokens"] == 188
    assert info["tokens"] == 188

    stats_lines = [json.loads(line) for line in stats_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(stats_lines) == 1
    assert stats_lines[0]["total_tokens"] == 188
    assert stats_lines[0]["tokens"] == 188

    # Also test WrappedGroqProvider directly with response.usage.total_tokens
    class FakeGroqUsage:
        total_tokens = 256

    class FakeGroqMsg:
        content = json.dumps({"ops": []})

    class FakeGroqChoice:
        message = FakeGroqMsg()

    class FakeGroqResp:
        usage = FakeGroqUsage()
        choices = [FakeGroqChoice()]

    class FakeGroqCompletions:
        def create(self, **kwargs):
            return FakeGroqResp()

    class FakeGroqChat:
        completions = FakeGroqCompletions()

    class FakeGroqClient:
        chat = FakeGroqChat()

    wrapped_groq = WrappedGroqProvider("groq", client_override=FakeGroqClient())
    wrapped_groq.generate(system="sys", user="usr")
    assert wrapped_groq.last_tokens == 256

    # And WrappedGeminiProvider directly with usage_metadata.total_token_count
    class FakeGeminiUsage:
        total_token_count = 384

    class FakeGeminiResp:
        usage_metadata = FakeGeminiUsage()
        text = json.dumps({"ops": []})

    class FakeGeminiModels:
        def generate_content(self, **kwargs):
            return FakeGeminiResp()

    class FakeGeminiClient:
        models = FakeGeminiModels()

    wrapped_gemini = WrappedGeminiProvider("gemini", client_override=FakeGeminiClient())
    wrapped_gemini.generate(system="sys", user="usr")
    assert wrapped_gemini.last_tokens == 384


def test_multi_turn_retry_messages_sent(
    tmp_path: pathlib.Path,
    valid_spec_dict: dict,
    sample_blueprints: dict[str, BlueprintWrapper],
):
    """Full-spec retry sends multi-turn messages (system, user, assistant, user feedback max 15)."""
    from generator.llm import make_full_spec_system_prompt

    class MultiTurnFakeProvider(LLMProvider):
        def __init__(self, responses: list[str]):
            self.name = "multiturn_fake"
            self.responses = list(responses)
            self.calls: list[dict[str, Any]] = []

        def generate(
            self,
            system: str,
            user: str,
            max_tokens: int = 4000,
            messages: list[dict[str, str]] | None = None,
        ) -> str:
            self.calls.append({"system": system, "user": user, "messages": messages, "max_tokens": max_tokens})
            return self.responses.pop(0)

    nlp = FakeNLP(domain="library", confidence=0.10)
    invalid_raw = json.dumps({"app_name": "broken"})
    valid_custom_spec = copy.deepcopy(valid_spec_dict)
    valid_custom_spec["app_name"] = "MultiTurnApp"
    valid_raw = json.dumps(valid_custom_spec)

    provider = MultiTurnFakeProvider(responses=[invalid_raw, valid_raw])

    spec, info = generate_spec(
        prompt="Build a completely custom app",
        theme="ocean",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=tmp_path / "cache",
        candidates_dir=tmp_path / "candidates",
        stats_file=tmp_path / "stats.jsonl",
    )

    assert info["source"] == "groq"
    assert len(provider.calls) == 2

    # Attempt 1: 2 messages (system, user)
    call_1 = provider.calls[0]
    assert call_1["messages"] is not None
    assert len(call_1["messages"]) == 2
    assert call_1["messages"][0]["role"] == "system"
    assert call_1["messages"][1]["role"] == "user"

    # Attempt 2: 4 multi-turn messages (system, user, assistant=invalid_raw, user=validation errors)
    call_2 = provider.calls[1]
    assert call_2["messages"] is not None
    msgs = call_2["messages"]
    assert len(msgs) == 4
    assert msgs[0]["role"] == "system"
    assert "Theme must be ocean" in msgs[0]["content"]
    assert msgs[1]["role"] == "user"
    assert msgs[2]["role"] == "assistant"
    assert msgs[2]["content"] == invalid_raw
    assert msgs[3]["role"] == "user"
    assert "The previous attempt failed validation with these errors:" in msgs[3]["content"]


def test_parameterized_full_spec_prompt_and_library_example():
    """make_full_spec_system_prompt parameterizes theme, enforces 1-15 entities and 1-6 roles, and includes library example."""
    from generator.llm import make_full_spec_system_prompt, _FULL_SPEC_SYSTEM_PROMPT

    prompt_forest = make_full_spec_system_prompt("forest")
    assert "Theme must be forest" in prompt_forest
    assert "- theme: forest" in prompt_forest
    assert "- entities: 1-15 items" in prompt_forest
    assert "- roles: 1-6 items" in prompt_forest
    assert "LibraryManager" in prompt_forest

    prompt_ocean = make_full_spec_system_prompt("ocean")
    assert "Theme must be ocean" in prompt_ocean
    assert "- theme: ocean" in prompt_ocean

    assert "Theme must be midnight" in _FULL_SPEC_SYSTEM_PROMPT


def test_business_request_rejects_cached_and_full_specs_missing_ownership(tmp_path, sample_blueprints, valid_spec_dict):
    import hashlib
    from generator.llm import _CACHE_VERSION

    prompt = "Library app where members see only their own loans"
    good = copy.deepcopy(valid_spec_dict)
    good["entities"][1]["ownership"] = {"privileged_roles": ["admin"]}
    provider = FakeProvider(responses=[json.dumps(valid_spec_dict), json.dumps(good)])
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    key = hashlib.sha256(json.dumps([prompt, "midnight"], ensure_ascii=False).encode()).hexdigest()
    (cache_dir / (key + ".json")).write_text(json.dumps({"version": _CACHE_VERSION, "spec": valid_spec_dict, "access_requirements": []}))
    kwargs = dict(prompt=prompt, theme="midnight", nlp=FakeNLP(), providers=[provider],
                  blueprints=sample_blueprints, cache_dir=cache_dir, stats_file=tmp_path / "stats",
                  candidates_dir=tmp_path / "candidates")
    spec, info = generate_spec(**kwargs)
    assert info["source"] == "groq"
    assert len(provider.calls) == 2  # no blueprint patch; retry the missing requirement
    assert spec.entities[1].ownership.privileged_roles == ["admin"]
    assert generate_spec(**kwargs)[1]["source"] == "cache"


@pytest.mark.parametrize("prompt", [
    "Library workflow", "Library validation rules", "Library reports", "Library calculated fields",
    "Library decrement stock", "Inventory quantity must be nonnegative", "Inventory quantity must be at least zero",
    "Clinic end date must be on or after start date", "Sales confirm an order when sufficient stock",
    "Sales total is quantity multiplied by price",
])
def test_advanced_requests_never_accept_unchanged_blueprint(tmp_path, sample_blueprints, valid_spec_dict, prompt):
    provider = FakeProvider(responses=[json.dumps(valid_spec_dict)] * 3)
    with pytest.raises(SpecError):
        generate_spec(prompt, "midnight", nlp=FakeNLP(), providers=[provider], blueprints=sample_blueprints,
                      cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats", candidates_dir=tmp_path / "cand")
    assert len(provider.calls) == 3
    assert all("Generate an AppSpec" in call["messages"][1]["content"] for call in provider.calls)


def test_business_fields_are_not_silently_normalized_away(valid_spec_dict):
    from generator.llm import _finalize_spec
    bad = copy.deepcopy(valid_spec_dict)
    bad["entities"][0]["fields"][0]["formula"] = "anything"
    with pytest.raises(ValueError, match="business behavior"):
        _finalize_spec(bad, "midnight")


@pytest.mark.parametrize("location", ["top", "entity", "field", "entity_item", "field_item"])
def test_unsupported_business_metadata_is_not_silently_removed(valid_spec_dict, location):
    from generator.llm import _finalize_spec
    bad = copy.deepcopy(valid_spec_dict)
    if location == "top":
        bad["automations"] = ["send something"]
    elif location == "entity":
        bad["entities"][0]["triggers"] = ["run something"]
    elif location == "field":
        bad["entities"][0]["fields"][0]["on_save"] = "run something"
    elif location == "entity_item":
        bad["entities"].append("run something")
    else:
        bad["entities"][0]["fields"].append("run something")
    with pytest.raises(ValueError):
        _finalize_spec(bad, "midnight")


def test_generic_dashboard_does_not_require_a_report(tmp_path, sample_blueprints):
    provider = FakeProvider()
    _, info = generate_spec("Library management dashboard", "midnight", nlp=FakeNLP(), providers=[provider],
                            blueprints=sample_blueprints, cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats")
    assert info["source"] == "blueprint" and not provider.calls


def test_calculation_request_accepts_full_spec_then_cache(tmp_path, sample_blueprints, valid_spec_dict):
    good = copy.deepcopy(valid_spec_dict)
    book = good["entities"][0]
    book["fields"].append({"name": "quantity", "type": "integer"})
    book["calculations"] = [{"name": "total", "expression": {"op": "field", "field": "quantity"}}]
    provider = FakeProvider(responses=[json.dumps(good)])
    kwargs = dict(prompt="Library calculated fields", theme="midnight", nlp=FakeNLP(), providers=[provider],
                  blueprints=sample_blueprints, cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats",
                  candidates_dir=tmp_path / "cand")
    spec, info = generate_spec(**kwargs)
    assert info["source"] == "groq" and spec.entities[0].calculations[0].name == "total"
    assert generate_spec(**kwargs)[1]["source"] == "cache"
    assert len(provider.calls) == 1


def test_effect_request_requires_transition_effect_and_accepts_valid_full_spec(tmp_path, sample_blueprints, valid_spec_dict):
    good = copy.deepcopy(valid_spec_dict)
    book = good["entities"][0]
    book["fields"].append({"name": "available", "type": "integer", "required": True})
    book["workflow"] = {"field": "status", "initial": "Available", "transitions": [{
        "name": "issue", "from_states": ["Available"], "to_state": "Loaned", "roles": ["admin"],
        "effects": [{"kind": "adjust", "target": "self", "field": "available", "amount": -1, "minimum": 0}]}]}
    provider = FakeProvider(responses=[json.dumps(valid_spec_dict), json.dumps(good)])
    kwargs = dict(prompt="Library decrement stock", theme="midnight", nlp=FakeNLP(), providers=[provider],
                  blueprints=sample_blueprints, cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats",
                  candidates_dir=tmp_path / "cand")
    spec, info = generate_spec(**kwargs)
    assert info["source"] == "groq" and spec.entities[0].workflow.transitions[0].effects
    assert len(provider.calls) == 2


def test_business_spec_does_not_repair_away_a_missing_relationship(valid_spec_dict):
    from pydantic import ValidationError
    from generator.llm import _finalize_spec
    bad = copy.deepcopy(valid_spec_dict)
    bad["entities"][1]["ownership"] = {"privileged_roles": ["admin"]}
    bad["entities"][1]["fields"][0]["to"] = "Missing"
    with pytest.raises(ValidationError):
        _finalize_spec(bad, "midnight")


def test_empty_ownership_is_valid_and_protects_against_destructive_repair(valid_spec_dict):
    from pydantic import ValidationError
    from generator.llm import _finalize_spec
    spec = copy.deepcopy(valid_spec_dict)
    spec["entities"][1]["ownership"] = {}
    assert _finalize_spec(spec, "midnight").entities[1].ownership is not None
    spec["entities"][1]["fields"][0]["to"] = "Missing"
    with pytest.raises(ValidationError):
        _finalize_spec(spec, "midnight")


@pytest.mark.parametrize("section,value", [("workflow", {}), ("rules", {}), ("calculations", {}), ("reports", {})])
def test_malformed_empty_business_sections_are_rejected(valid_spec_dict, section, value):
    from pydantic import ValidationError
    from generator.llm import _finalize_spec
    spec = copy.deepcopy(valid_spec_dict)
    (spec if section == "reports" else spec["entities"][0])[section] = value
    with pytest.raises(ValidationError):
        _finalize_spec(spec, "midnight")


def test_patch_prompt_and_op_cap_20(
    tmp_path: pathlib.Path,
    sample_blueprints: dict[str, BlueprintWrapper],
):
    """Patch prompt uses concrete Tag example without [...] and caps ops at 20."""
    from generator.llm import _PATCH_SYSTEM_PROMPT, _PATCH_USER_TEMPLATE

    assert "20 patch operations" in _PATCH_SYSTEM_PROMPT
    assert "20 operations" in _PATCH_SYSTEM_PROMPT
    assert "20 patch operations" in _PATCH_USER_TEMPLATE
    assert '"name": "Tag"' in _PATCH_SYSTEM_PROMPT
    assert '"fields": [...]' not in _PATCH_SYSTEM_PROMPT

    # Verify 15 ops are preserved (previously capped at 10)
    ops_15 = [{"op": "add_role", "role": f"role_{i}"} for i in range(15)]
    provider = FakeProvider("groq_1", responses=[json.dumps({"ops": ops_15})])
    nlp = FakeNLP(domain="library", confidence=0.60)

    spec, info = generate_spec(
        prompt="Library with roles",
        theme="midnight",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=tmp_path / "cache",
        stats_file=tmp_path / "stats.jsonl",
    )
    assert info["source"] == "blueprint+patch"
    assert len(spec.roles) > 2


def test_swallowed_exceptions_log_warnings(
    tmp_path: pathlib.Path,
    sample_blueprints: dict[str, BlueprintWrapper],
    caplog: pytest.LogCaptureFixture,
):
    """Corrupted cache, bad stats path, and failing NLP extraction log warnings instead of swallowing."""
    import logging

    # 1. Corrupted cache
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    prompt = "book catalog"
    theme = "midnight"
    import hashlib
    cache_key = hashlib.sha256(json.dumps([prompt, theme], ensure_ascii=False).encode("utf-8")).hexdigest()
    (cache_dir / f"{cache_key}.json").write_text("{corrupt json", encoding="utf-8")

    nlp = FakeNLP(domain="library", confidence=0.90)
    provider = FakeProvider("groq_1")

    with caplog.at_level(logging.WARNING):
        spec, info = generate_spec(
            prompt=prompt,
            theme=theme,
            nlp=nlp,
            providers=[provider],
            blueprints=sample_blueprints,
            cache_dir=cache_dir,
            stats_file=tmp_path / "stats.jsonl",
        )
    assert any("Failed to load cached spec" in record.message for record in caplog.records)

    # 2. Failing stats path
    from generator.llm import _append_stats
    bad_stats_path = tmp_path / "nonexistent_dir" / "\0invalid_filename"
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        _append_stats(bad_stats_path, {"source": "test"})
    assert any("Failed to append stats" in record.message for record in caplog.records)

    # 3. Failing NLP extract
    class ErrorNLP(FakeNLP):
        def extract(self, prompt: str):
            raise RuntimeError("NER model failed")

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        generate_spec(
            prompt="book catalog",
            theme="midnight",
            nlp=ErrorNLP(domain="library", confidence=0.95),
            providers=[provider],
            blueprints=sample_blueprints,
            cache_dir=tmp_path / "cache2",
            stats_file=tmp_path / "stats.jsonl",
        )
    assert any("NLP extraction failed" in record.message for record in caplog.records)


def test_full_spec_large_model_escalation_only_on_third_attempt(
    tmp_path: pathlib.Path,
    valid_spec_dict: dict,
    sample_blueprints: dict[str, BlueprintWrapper],
    monkeypatch: pytest.MonkeyPatch,
):
    """Large model is used only on the third full-spec attempt; attempts 1 and 2 use the default model."""
    monkeypatch.setenv("GROQ_MODEL", "mock-default-model")
    monkeypatch.setenv("GROQ_MODEL_LARGE", "mock-large-model")
    monkeypatch.setattr("generator.make_dataset.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setattr("generator.make_blueprints.load_dotenv", lambda *args, **kwargs: None)

    nlp = FakeNLP(domain="library", confidence=0.10)
    invalid_raw = json.dumps({"app_name": "broken"})
    valid_raw = json.dumps(valid_spec_dict)

    provider = FakeProvider(responses=[invalid_raw, invalid_raw, valid_raw])
    stats_file = tmp_path / "stats.jsonl"

    spec, info = generate_spec(
        prompt="A completely unique custom app",
        theme="midnight",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=tmp_path / "cache",
        candidates_dir=tmp_path / "candidates",
        stats_file=stats_file,
    )

    assert info["source"] == "groq"
    assert len(provider.calls) == 3
    # First two attempts use default model
    assert provider.calls[0]["model"] == "mock-default-model"
    assert provider.calls[1]["model"] == "mock-default-model"
    # Third attempt escalates to large model
    assert provider.calls[2]["model"] == "mock-large-model"
    assert info["model"] == "mock-large-model"

    # Stats file contains the model name
    stats_lines = [json.loads(line) for line in stats_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(stats_lines) == 1
    assert stats_lines[0]["model"] == "mock-large-model"


def test_full_spec_success_on_first_attempt_uses_default_model(
    tmp_path: pathlib.Path,
    valid_spec_dict: dict,
    sample_blueprints: dict[str, BlueprintWrapper],
    monkeypatch: pytest.MonkeyPatch,
):
    """Full-spec success on first attempt uses the default model and not the large model."""
    monkeypatch.setenv("GROQ_MODEL", "mock-default-model")
    monkeypatch.setenv("GROQ_MODEL_LARGE", "mock-large-model")
    monkeypatch.setattr("generator.make_dataset.load_dotenv", lambda *args, **kwargs: None)

    nlp = FakeNLP(domain="library", confidence=0.10)
    provider = FakeProvider(responses=[json.dumps(valid_spec_dict)])
    stats_file = tmp_path / "stats.jsonl"

    spec, info = generate_spec(
        prompt="A completely unique custom app",
        theme="midnight",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=tmp_path / "cache",
        candidates_dir=tmp_path / "candidates",
        stats_file=stats_file,
    )

    assert info["source"] == "groq"
    assert len(provider.calls) == 1
    assert provider.calls[0]["model"] == "mock-default-model"
    assert info["model"] == "mock-default-model"

    stats_lines = [json.loads(line) for line in stats_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(stats_lines) == 1
    assert stats_lines[0]["model"] == "mock-default-model"


def test_patches_use_default_model(
    tmp_path: pathlib.Path,
    sample_blueprints: dict[str, BlueprintWrapper],
    monkeypatch: pytest.MonkeyPatch,
):
    """Patches use the default model from GROQ_MODEL, not the large model."""
    monkeypatch.setenv("GROQ_MODEL", "mock-patch-model")
    monkeypatch.setenv("GROQ_MODEL_LARGE", "mock-large-model")
    monkeypatch.setattr("generator.make_dataset.load_dotenv", lambda *args, **kwargs: None)

    nlp = FakeNLP(domain="library", confidence=0.55)
    ops = [{"op": "add_role", "role": "assistant"}]
    provider = FakeProvider(responses=[json.dumps({"ops": ops})])
    stats_file = tmp_path / "stats.jsonl"

    spec, info = generate_spec(
        prompt="Library app with assistant role",
        theme="midnight",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=tmp_path / "cache",
        stats_file=stats_file,
    )

    assert info["source"] == "blueprint+patch"
    assert len(provider.calls) == 1
    assert provider.calls[0]["model"] == "mock-patch-model"
    assert info["model"] == "mock-patch-model"

    stats_lines = [json.loads(line) for line in stats_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(stats_lines) == 1
    assert stats_lines[0]["model"] == "mock-patch-model"


def test_missing_groq_model_fallback(
    tmp_path: pathlib.Path,
    valid_spec_dict: dict,
    sample_blueprints: dict[str, BlueprintWrapper],
    monkeypatch: pytest.MonkeyPatch,
):
    """When GROQ_MODEL is unset or empty, it falls back to openai/gpt-oss-20b."""
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.delenv("GROQ_MODEL_LARGE", raising=False)
    monkeypatch.setattr("generator.make_dataset.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setattr("generator.make_blueprints.load_dotenv", lambda *args, **kwargs: None)

    # 1. llm.py fallback test
    nlp = FakeNLP(domain="library", confidence=0.10)
    provider = FakeProvider(responses=[json.dumps(valid_spec_dict)])
    stats_file = tmp_path / "stats.jsonl"

    spec, info = generate_spec(
        prompt="A library management system for books and loans where members can read books and loans.",
        theme="midnight",
        nlp=nlp,
        providers=[provider],
        blueprints=sample_blueprints,
        cache_dir=tmp_path / "cache",
        candidates_dir=tmp_path / "candidates",
        stats_file=stats_file,
    )

    assert info["source"] == "groq"
    assert len(provider.calls) == 1
    assert info["model"] == "openai/gpt-oss-20b"
    assert provider.calls[0]["model"] == "openai/gpt-oss-20b"

    # 2. make_blueprints.py _groq_model fallback test
    from generator.make_blueprints import _groq_model
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setenv("GROQ_MODEL_SMALL", "small-model-test")
    assert _groq_model() == "small-model-test"

    monkeypatch.delenv("GROQ_MODEL_SMALL", raising=False)
    assert _groq_model() == "openai/gpt-oss-20b"


def test_provider_pool_order_gemini_and_daily_limit(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
):
    """Provider pool orders Groq keys then Gemini; Gemini uses GEMINI_MODEL; daily limit moves to next key."""
    from generator.make_dataset import build_provider_pool
    from generator.llm import _call_providers
    from generator import make_dataset
    from unittest.mock import Mock
    import socket
    import groq
    from google import genai

    forbidden = Mock(side_effect=AssertionError("Real SDK/network access in provider-pool test"))
    monkeypatch.setattr(groq.Groq, "__init__", forbidden)
    monkeypatch.setattr(genai.Client, "__init__", forbidden)
    for target, attribute in ((socket, "create_connection"), (socket, "getaddrinfo"),
                              (socket.socket, "connect"), (socket.socket, "connect_ex")):
        monkeypatch.setattr(target, attribute, forbidden)
    groq_client, gemini_client = object(), object()
    monkeypatch.setattr(make_dataset.GroqProvider, "_init_client", lambda self, key: groq_client)
    monkeypatch.setattr(make_dataset.GeminiProvider, "_init_client", lambda self, key: gemini_client)

    monkeypatch.setattr("generator.make_dataset.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("GROQ_API_KEY_1", "gkey1")
    monkeypatch.setenv("GROQ_API_KEY_2", "gkey2")
    monkeypatch.setenv("GROQ_API_KEY_3", "gkey3")
    monkeypatch.setenv("GEMINI_API_KEY", "gemkey")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")

    pool = build_provider_pool()
    assert len(pool) == 4
    assert [p.name for p in pool] == ["groq_1", "groq_2", "groq_3", "gemini"]
    assert pool[0].model == "openai/gpt-oss-20b"
    assert pool[3].model == "gemini-2.5-flash"
    assert all(provider.client is groq_client for provider in pool[:3])
    assert pool[3].client is gemini_client

    # Key-specific daily limit switches to next provider
    class DailyLimitProvider(LLMProvider):
        def __init__(self, name: str):
            self.name = name
            self.calls = []

        def generate(self, system: str, user: str, max_tokens: int = 4000, **kwargs):
            self.calls.append({"user": user})
            raise RuntimeError("rate limit: tokens per day (TPD) exceeded")

    class WorkingProvider(LLMProvider):
        def __init__(self, name: str):
            self.name = name
            self.calls = []

        def generate(self, system: str, user: str, max_tokens: int = 4000, **kwargs):
            self.calls.append({"user": user})
            return json.dumps({"status": "ok"})

    p1 = DailyLimitProvider("groq_1")
    p2 = WorkingProvider("groq_2")

    raw, prov_name, tokens, model = _call_providers([p1, p2], "sys", "usr")
    assert prov_name == "groq_2"
    assert len(p1.calls) == 1
    assert len(p2.calls) == 1
    assert getattr(p1, "_daily_limited", False) is True
    forbidden.assert_not_called()


@pytest.mark.parametrize("provider_class", [WrappedGroqProvider, WrappedGeminiProvider])
def test_missing_usage_does_not_reuse_previous_tokens(tmp_path, valid_spec_dict, provider_class):
    from types import SimpleNamespace as NS

    responses = iter(["{}", json.dumps(valid_spec_dict)])
    calls = []

    def respond(**kwargs):
        assert provider.last_tokens is None
        calls.append(kwargs)
        text = next(responses)
        response = NS(choices=[NS(message=NS(content=text))], text=text)
        if len(calls) == 1:
            response.usage = NS(total_tokens=188)
            response.usage_metadata = NS(total_token_count=188)
        return response

    client = NS(chat=NS(completions=NS(create=respond)), models=NS(generate_content=respond))
    provider = provider_class("test_provider", client_override=client)
    stats_file = tmp_path / "stats.jsonl"
    _, info = generate_spec(
        "custom app", "midnight", nlp=FakeNLP(ready=False), providers=[provider],
        blueprints={}, cache_dir=tmp_path / "cache", stats_file=stats_file,
        candidates_dir=tmp_path / "candidates",
    )

    assert len(calls) == 2
    assert provider.last_tokens is None
    assert info["total_tokens"] == 188
    assert info["tokens"] == 188
    stats = json.loads(stats_file.read_text(encoding="utf-8"))
    assert stats["total_tokens"] == 188
    assert stats["tokens"] == 188


@pytest.mark.parametrize("invalid_kind", ["json", "schema", "constraint"])
@pytest.mark.parametrize("invalid_count", [0, 1, 3])
def test_validation_retry_count_started_attempts(tmp_path, valid_spec_dict, invalid_kind, invalid_count):
    valid = copy.deepcopy(valid_spec_dict)
    valid["app_name"] = "RequestedApp"
    invalid = {
        "json": "not json",
        "schema": "{}",
        "constraint": json.dumps({**valid, "app_name": "WrongApp"}),
    }[invalid_kind]
    responses = [invalid] * invalid_count
    if invalid_count < 3:
        responses.append(json.dumps(valid))
    provider = FakeProvider(responses=responses)
    stats_file = tmp_path / "stats.jsonl"
    kwargs = dict(
        prompt="custom app, call it RequestedApp", theme="midnight",
        nlp=FakeNLP(ready=False), providers=[provider], blueprints={},
        cache_dir=tmp_path / "cache", candidates_dir=tmp_path / "candidates",
        stats_file=stats_file,
    )
    if invalid_count == 3:
        with pytest.raises(SpecError, match="failed after 3 attempts"):
            generate_spec(**kwargs)
    else:
        _, info = generate_spec(**kwargs)
        assert info["validation_retry_count"] == invalid_count
    stats = json.loads(stats_file.read_text(encoding="utf-8"))
    assert stats["validation_retry_count"] == min(invalid_count, 2)
    assert stats["source"] == ("failed" if invalid_count == 3 else "groq")
    assert len(provider.calls) == min(invalid_count + 1, 3)


@pytest.mark.parametrize("error", [OSError("disk failed"), RuntimeError("unexpected"), ValueError("save failed")])
def test_accepted_spec_cache_failure_never_regenerates(tmp_path, valid_spec_dict, monkeypatch, error, caplog):
    def fail_save(*args, **kwargs):
        raise error

    monkeypatch.setattr("generator.llm._save_cached_spec", fail_save)
    provider = FakeProvider(responses=[json.dumps(valid_spec_dict)] * 3)
    stats_file = tmp_path / "stats.jsonl"
    # The old three-call expectation repeated successful paid work for a disk
    # failure. Cache persistence is nonessential and must not cause generation.
    spec, info = generate_spec(
            "custom app", "midnight", nlp=FakeNLP(ready=False), providers=[provider],
            blueprints={}, cache_dir=tmp_path / "cache", stats_file=stats_file,
            candidates_dir=tmp_path / "candidates",
        )
    stats = json.loads(stats_file.read_text(encoding="utf-8"))
    assert spec.app_name == valid_spec_dict["app_name"]
    assert info["source"] == stats["source"] == "groq"
    assert stats["validation_retry_count"] == 0
    assert len(provider.calls) == 1
    assert "Accepted specification cache write failed" in caplog.text


@pytest.mark.parametrize("invalid_first", [False, True])
def test_validation_retry_count_excludes_provider_fallback(tmp_path, valid_spec_dict, invalid_first):
    failing = FakeProvider(responses=["{}", RuntimeError("unavailable")] if invalid_first else [RuntimeError("unavailable")])
    working = FakeProvider(responses=[json.dumps(valid_spec_dict)])
    stats_file = tmp_path / "stats.jsonl"
    _, info = generate_spec(
        "custom app", "midnight", nlp=FakeNLP(ready=False), providers=[failing, working],
        blueprints={}, cache_dir=tmp_path / "cache", stats_file=stats_file,
        candidates_dir=tmp_path / "candidates",
    )
    assert info["validation_retry_count"] == int(invalid_first)
    stats = json.loads(stats_file.read_text(encoding="utf-8"))
    assert stats["validation_retry_count"] == int(invalid_first)
    assert len(failing.calls) == 1 + int(invalid_first)
    assert len(working.calls) == 1


@pytest.mark.parametrize("domain,prompt", [
    ("library", "A library system should keep books and authors for efficient operations."),
    ("library", "A library system should track books and authors."),
    ("library", "A library system lets us manage books and roles."),
    ("tuition_center", "The tuition center should keep students, teachers, courses, enrollments and payments for efficient operations."),
    ("ngo_donations", "An NGO system should keep donors, campaigns, donations, volunteers and expenses for efficient operations."),
])
def test_prose_does_not_invent_concepts(tmp_path, domain, prompt):
    from generator.engine import load_blueprints
    provider = FakeProvider()
    spec, info = generate_spec(prompt, "midnight", nlp=FakeNLP(domain=domain, confidence=0.99),
                              providers=[provider], blueprints=load_blueprints(),
                              cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats",
                              candidates_dir=tmp_path / "candidates")
    assert info["source"] == "blueprint"
    assert provider.calls == []


@pytest.mark.parametrize("prompt,concept", [
    ("Library: add an operations field to Book", "operations"),
    ("Library: add a shelf_code field to Book", "shelf_code"),
    ("Clinic: add emergency contact to each Patient", "emergency contact"),
    ("Gym with a cafe and shop", "cafe"),
    ("Gym with a cafe and shop", "shop"),
    ("Library with a new auditor role", "auditor"),
    ("Library with a spectrometer", "spectrometer"),
])
def test_explicit_and_unknown_concepts_survive_prose_filter(prompt, concept):
    from generator.llm import _get_uncovered_terms
    assert concept in _get_uncovered_terms(prompt, None)


def test_negated_domain_not_reintroduced_as_concept():
    from generator.llm import _get_uncovered_terms
    assert "library" not in _get_uncovered_terms("Dont make a library, make a gym for workouts.", None, extracted_all=["library", "gym"])


@pytest.mark.parametrize("prompt", ["add books", "edit customers", "delete records", "remove parking spots"])
def test_bare_record_actions_are_not_schema_instructions(prompt, valid_spec_dict):
    from generator.request_text import schema_instructions
    from generator.request_constraints import validate_request_constraints
    from generator.llm import _requires_customization
    assert schema_instructions(prompt) == []
    assert not _requires_customization(prompt)
    validate_request_constraints(prompt, AppSpec.model_validate(valid_spec_dict))


def test_modal_record_actions_validate_permissions_not_schema(valid_spec_dict):
    from generator.request_constraints import validate_request_constraints
    spec = AppSpec.model_validate(valid_spec_dict)
    validate_request_constraints("staff can remove books", spec)
    with pytest.raises(ValueError, match="permissions"):
        validate_request_constraints("members can edit books", spec)
    spec.entities[0].permissions["member"] = "ru"
    validate_request_constraints("members can edit books", spec)
    spec.roles.append("staff")
    with pytest.raises(ValueError, match="permissions"):
        validate_request_constraints("staff can remove books", spec)
    spec.entities[0].permissions["staff"] = "d"
    validate_request_constraints("staff can remove books", spec)
    spec.entities.pop(0)
    with pytest.raises(ValueError, match="targets"):
        validate_request_constraints("staff can remove books", spec)


@pytest.mark.parametrize("prompt,ops", [
    ("Library app, add a shelf_code field to Book", [{"op": "add_field", "entity": "Book", "field": {"name": "shelf_code", "type": "text"}}]),
    ("Library app, add emergency contact to each Book", [{"op": "add_field", "entity": "Book", "field": {"name": "emergency_contact", "type": "text"}}]),
    ("Library app, remove the Loan entity", [{"op": "remove_entity", "entity": "Loan"}]),
    ("Library app, remove the status field from Book", [{"op": "remove_field", "entity": "Book", "field": "status"}]),
    ("Library app, add a Tag entity", [{"op": "add_entity", "entity": {"name": "Tag", "fields": [{"name": "name", "type": "text"}], "permissions": {"admin": "crud"}}}]),
])
@pytest.mark.parametrize("bad_patch", ["rename", "wrong_field"])
def test_structural_postconditions_across_patch_full_and_cache(tmp_path, sample_blueprints, valid_spec_dict, prompt, ops, bad_patch):
    import hashlib
    from generator.engine import apply_patch
    from generator.llm import _CACHE_VERSION
    good = apply_patch(valid_spec_dict, ops)
    wrong = [{"op": "rename_app", "new_name": "Unrelated"}] if bad_patch == "rename" else [{"op": "add_field", "entity": "Book", "field": {"name": "wrong", "type": "text"}}]
    provider = FakeProvider(responses=[json.dumps({"ops": wrong}), json.dumps(valid_spec_dict), json.dumps(good)])
    kwargs = dict(prompt=prompt, theme="midnight", nlp=FakeNLP(), providers=[provider], blueprints=sample_blueprints,
                  cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats", candidates_dir=tmp_path / "cand")
    key = hashlib.sha256(json.dumps([prompt, "midnight"], ensure_ascii=False).encode()).hexdigest()
    cache = tmp_path / "cache" / (key + ".json")
    cache.parent.mkdir()
    # Even a current-version stale result must fail constraint revalidation.
    cache.write_text(json.dumps({"version": _CACHE_VERSION, "spec": valid_spec_dict, "access_requirements": []}))
    spec, info = generate_spec(**kwargs)
    assert spec.model_dump() == AppSpec.model_validate(good).model_dump()
    assert info["source"] == "groq"
    assert len(provider.calls) == 3
    assert generate_spec(**kwargs)[1]["source"] == "cache"
    # A directly compliant patch remains accepted.
    cache.unlink()
    provider.responses = [json.dumps({"ops": ops})]
    assert generate_spec(**kwargs)[1]["source"] == "blueprint+patch"


@pytest.mark.parametrize("prompt", [
    "members cannot create or delete books",
    "members cannot create, edit or delete books and loans",
    "members cannot delete books and can read loans",
    "members cannot create or delete books and loans, but can read books",
])
def test_coordinated_denials_and_positive_clause_scope(valid_spec_dict, prompt):
    from generator.request_constraints import validate_request_constraints
    good = AppSpec.model_validate(valid_spec_dict)
    validate_request_constraints(prompt, good)
    bad = good.model_copy(deep=True)
    bad.entities[0].permissions["member"] = "rd"
    with pytest.raises(ValueError, match="permissions"):
        validate_request_constraints(prompt, bad)
    if "can read loans" in prompt:
        good.entities[1].permissions["member"] = "rd"
        validate_request_constraints(prompt, good)  # Book denial does not apply to Loan.


def test_old_routing_policy_cache_not_reused(tmp_path, sample_blueprints, valid_spec_dict):
    import hashlib
    from generator.llm import _CACHE_VERSION
    prompt = "library"
    key = hashlib.sha256(json.dumps([prompt, "midnight"]).encode()).hexdigest()
    cache = tmp_path / "cache"; cache.mkdir()
    stale = copy.deepcopy(valid_spec_dict); stale["app_name"] = "Stale"
    (cache / (key + ".json")).write_text(json.dumps({"version": _CACHE_VERSION - 1, "spec": stale}))
    spec, info = generate_spec(prompt, "midnight", nlp=FakeNLP(), providers=[FakeProvider()], blueprints=sample_blueprints,
                              cache_dir=cache, stats_file=tmp_path / "stats")
    assert info["source"] == "blueprint"
    assert spec.app_name != "Stale"


class ScriptedUsageProvider(FakeProvider):
    def __init__(self, steps):
        super().__init__()
        self.steps = iter(steps)

    def generate(self, **kwargs):
        self.calls.append(kwargs)
        response, tokens = next(self.steps)
        if tokens is not None:
            self.last_tokens = tokens  # Missing report deliberately leaves any stale value untouched.
        if isinstance(response, Exception):
            raise response
        return response


@pytest.mark.parametrize("failed_tokens,complete,total", [(7, True, 18), (None, False, 11)])
def test_fallback_keeps_failed_invocation_usage(tmp_path, valid_spec_dict, failed_tokens, complete, total):
    failed = ScriptedUsageProvider([(RuntimeError("unavailable"), failed_tokens)])
    good = ScriptedUsageProvider([(json.dumps(valid_spec_dict), 11)])
    _, info = generate_spec("custom app", "midnight", nlp=FakeNLP(ready=False), providers=[failed, good],
                            blueprints={}, cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats", candidates_dir=tmp_path / "cand")
    assert info["total_tokens"] == total
    assert info["usage_complete"] is complete
    assert len(failed.calls) == len(good.calls) == 1


def test_same_provider_retry_and_stale_usage_reset(monkeypatch, valid_spec_dict):
    from generator.llm import _call_providers
    monkeypatch.setattr("generator.llm.time.sleep", lambda seconds: None)
    provider = ScriptedUsageProvider([(RuntimeError("429 per minute; try again in 0"), 7), (json.dumps(valid_spec_dict), 11)])
    outcome = _call_providers([provider], "system", "user")
    assert outcome.tokens == 18 and outcome.usage_complete
    provider.steps = iter([(json.dumps(valid_spec_dict), None)])
    outcome = _call_providers([provider], "system", "user")
    assert outcome.tokens is None and not outcome.usage_complete
    assert len(provider.calls) == 3


def test_all_provider_failure_keeps_known_usage():
    from generator.llm import _call_providers, ProviderError
    with pytest.raises(ProviderError) as failure:
        _call_providers([ScriptedUsageProvider([(RuntimeError("failed"), 7)]),
                         ScriptedUsageProvider([(RuntimeError("failed"), None)])], "system", "user")
    assert failure.value.known_tokens == 7
    assert failure.value.usage_complete is False


def test_patch_then_full_fallback_usage_not_double_counted(tmp_path, sample_blueprints, valid_spec_dict):
    good = copy.deepcopy(valid_spec_dict)
    good["entities"][0]["fields"].append({"name": "operations", "type": "text"})
    first = ScriptedUsageProvider([("not JSON", 3), (RuntimeError("failed"), 7)])
    second = ScriptedUsageProvider([(json.dumps(good), 11)])
    _, info = generate_spec("Library add an operations field to Book", "midnight", nlp=FakeNLP(),
                            providers=[first, second], blueprints=sample_blueprints,
                            cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats", candidates_dir=tmp_path / "cand")
    assert info["total_tokens"] == 21 and info["usage_complete"]


def test_candidate_failure_returns_valid_spec_once(tmp_path, valid_spec_dict, caplog):
    candidates = tmp_path / "not_a_directory"; candidates.write_text("keep")
    provider = FakeProvider(responses=[json.dumps(valid_spec_dict)])
    spec, info = generate_spec("custom app", "midnight", nlp=FakeNLP(ready=False), providers=[provider],
                              blueprints={}, cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats", candidates_dir=candidates)
    assert spec.app_name == valid_spec_dict["app_name"] and info["source"] == "groq"
    assert len(provider.calls) == 1 and candidates.read_text() == "keep"
    assert "Accepted specification candidate write failed" in caplog.text


def test_compatibility_retry_usage_is_partial_without_first_report(valid_spec_dict):
    from types import SimpleNamespace as NS
    from generator.llm import _call_providers
    calls = []
    def respond(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise RuntimeError("unsupported parameter reasoning_effort")
        return NS(usage=NS(total_tokens=11), choices=[NS(message=NS(content=json.dumps(valid_spec_dict)))])
    provider = WrappedGroqProvider("fake", client_override=NS(chat=NS(completions=NS(create=respond))))
    outcome = _call_providers([provider], "system", "user")
    assert outcome.tokens == 11 and not outcome.usage_complete
    assert len(calls) == 2


def test_internal_provider_and_stats_errors_are_not_diagnostics(tmp_path, valid_spec_dict, monkeypatch, caplog):
    from generator import llm
    marker = "SYNTHETIC_INTERNAL_MARKER"
    failed = ScriptedUsageProvider([(RuntimeError(marker), 7)])
    with pytest.raises(SpecError) as error:
        generate_spec("custom app", "midnight", nlp=FakeNLP(ready=False), providers=[failed], blueprints={},
                      cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats", candidates_dir=tmp_path / "cand")
    assert marker not in str(error.value)
    monkeypatch.setattr(llm, "open", lambda *a, **k: (_ for _ in ()).throw(OSError(marker)), raising=False)
    llm._append_stats(tmp_path / "stats2", {"source": "failed"})
    assert marker not in caplog.text


def test_failed_compatibility_retry_keeps_known_prior_usage_partial():
    from types import SimpleNamespace as NS
    from generator.llm import _call_providers, ProviderError
    class BrokenResponse:
        usage = NS(total_tokens=7)
        @property
        def choices(self):
            raise RuntimeError("unsupported parameter reasoning_effort")
    calls = []
    def respond(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return BrokenResponse()
        raise RuntimeError("unavailable")
    provider = WrappedGroqProvider("fake", client_override=NS(chat=NS(completions=NS(create=respond))))
    with pytest.raises(ProviderError) as error:
        _call_providers([provider], "system", "user")
    assert error.value.known_tokens == 7
    assert not error.value.usage_complete
    assert len(calls) == 2


def test_full_spec_prompt_explains_explicit_junction_and_cardinality():
    from generator.llm import make_full_spec_system_prompt
    prompt = make_full_spec_system_prompt("forest")
    assert "unique=true" in prompt and "one-to-one" in prompt
    assert "explicit junction entity" in prompt and "Enrollment" in prompt
    assert "composite uniqueness" in prompt
