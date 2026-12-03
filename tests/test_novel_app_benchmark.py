"""Cold, offline acceptance checks for 30 requests outside the shipped catalog."""

import socket

import pytest

from generator import llm, make_dataset
from generator.engine import load_blueprints
from generator.nlp import SpecNLP
from tests.novel_app_support import (
    BY_ID, CASES, PILOT_CASES, THEME, FixtureProvider, full_spec, prompt_for,
    reference_spec, review, runtime_checks, spec_issues,
)
from web.requirements import blocks_build


@pytest.fixture(autouse=True)
def no_external_access(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("Unexpected network or environment discovery during offline benchmark")

    for module in (llm, make_dataset):
        monkeypatch.setattr(module, "load_dotenv", blocked)
        monkeypatch.setattr(module, "build_provider_pool", blocked)
    for name in ("create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, blocked)
    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, blocked)
    for name, value in (("HIGH_THRESHOLD", "0.80"), ("LOW_THRESHOLD", "0.30"), ("TFIDF_MIN", "0.10")):
        monkeypatch.setenv(name, value)


@pytest.fixture(scope="module")
def shipped():
    nlp = SpecNLP()
    assert nlp.ready and nlp.ner_ready
    catalog = load_blueprints()
    assert len(catalog) == 100
    return nlp, catalog


def test_benchmark_manifest(shipped):
    _, catalog = shipped
    assert len(BY_ID) == len({case["family"] for case in BY_ID.values()}) == 20
    assert len({case["app_name"] for case in BY_ID.values()}) == 20
    assert {case["app_name"] for case in BY_ID.values()}.isdisjoint(
        blueprint.spec.app_name for blueprint in catalog.values()
    )
    assert len({case["id"] for case in CASES["review"]}) == 10
    assert sum(case["expected"] == "ambiguous" for case in CASES["review"]) == 5
    assert all(BY_ID[key]["split"] == "holdout" for key in PILOT_CASES)


def test_live_slots_cap_actual_transport_calls(monkeypatch, tmp_path):
    import httpx
    from scripts import novel_app_live_pilot as pilot

    monkeypatch.setattr(pilot, "LEDGER", tmp_path)
    dispatched = []

    def transport(request):
        dispatched.append(request.url)
        return httpx.Response(200)

    for case_id in PILOT_CASES:
        for attempt in range(2):
            # Reconstruct the slot, as a restarted pilot would.
            slot = pilot.RequestSlot("gemini", case_id, "mock")
            with httpx.Client(transport=httpx.MockTransport(transport),
                              event_hooks={"request": [slot.reserve], "response": [slot.record_response]}) as client:
                if attempt:
                    with pytest.raises(RuntimeError, match="slot already used"):
                        client.post("https://example.invalid")
                else:
                    assert client.post("https://example.invalid").status_code == 200
    assert len(dispatched) == len(list(tmp_path.glob("*.json"))) == 2
    with pytest.raises(ValueError):
        pilot.RequestSlot("gemini", "unapproved_case", "mock")


def prepare(prompt, provider, directory, shipped):
    nlp, catalog = shipped
    return llm.generate_spec(
        prompt, THEME, nlp=nlp, blueprints=catalog, providers=[provider],
        cache_dir=directory / "cache", candidates_dir=directory / "candidates",
        stats_file=directory / "stats.jsonl",
    )


@pytest.mark.parametrize("case", CASES["supported"], ids=lambda case: case["id"])
def test_novel_supported_runtime(case, shipped, tmp_path):
    prompt = prompt_for(case)
    raw = reference_spec(case)
    provider = FixtureProvider(raw)
    spec, info = prepare(prompt, provider, tmp_path / "routed", shipped)
    assert info["source"] == "groq" and provider.calls == [{"mode": "full", "model": info["model"]}]
    forced_provider = FixtureProvider(raw)
    forced, _ = full_spec(prompt, [forced_provider], tmp_path / "full")
    assert forced == spec and len(forced_provider.calls) == 1
    assert spec_issues(case, spec) == []
    initial, resolved, blocked = review(prompt, spec, info["access_requirements"], selected=True)
    assert not blocked, [row for row in resolved if row["status"] in {"ambiguous", "unsupported", "missing"}]
    if case["mode"] in {"workflow", "owned"}:
        assert blocks_build(initial)
    log = runtime_checks(case, spec, tmp_path)
    assert log.returncode == 0, log.stdout + log.stderr


@pytest.mark.parametrize("case", CASES["review"], ids=lambda case: case["id"])
def test_novel_review_blocks_unresolved_requests(case, shipped, tmp_path):
    base = BY_ID[case["base"]]
    prompt = f"Make an app for {base['family'].replace('_', ' ')}. Call it {base['app_name']}. {case['request']}"
    provider = FixtureProvider(reference_spec(base))
    if case["expected"] == "rejected":
        with pytest.raises(llm.SpecError) as error:
            prepare(prompt, provider, tmp_path, shipped)
        assert error.value.public_code == case["category"] and not provider.calls
        return
    spec, info = prepare(prompt, provider, tmp_path, shipped)
    _, rows, blocked = review(prompt, spec, info["access_requirements"])
    assert blocked and any(row["status"] == case["expected"] and row["category"] == case["category"]
                           for row in rows), rows
