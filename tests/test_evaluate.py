"""
tests/test_evaluate.py
----------------------
Unit and integration tests for scripts/evaluate.py benchmark runner.
Verifies:
- Test prompt loader and sampling
- MockEvalProvider generation behavior
- Single-sample evaluation across modes
- Benchmark metric aggregation (valid rate, zero-Groq rate, tokens, latency)
- Markdown table formatting
- Stats file recording
- CLI execution with mock provider
"""

import json
import pathlib
import sys
from unittest.mock import patch
import pytest

from generator.spec_schema import AppSpec
from scripts.evaluate import (
    MockEvalProvider,
    evaluate_sample,
    format_benchmark_table,
    load_test_prompts,
    main,
    record_benchmark_stats,
    run_benchmark,
)


@pytest.fixture(autouse=True)
def offline_evaluation(tmp_path, monkeypatch):
    import socket
    from types import SimpleNamespace
    from unittest.mock import Mock

    import dotenv
    from generator import llm, make_blueprints, make_dataset
    from generator.spec_schema import BlueprintWrapper
    from scripts import evaluate

    def forbidden(*args, **kwargs):
        pytest.fail("Evaluation tests must not load dotenv, access real providers, or use the network")

    for name, value in (("HIGH_THRESHOLD", "0.80"), ("LOW_THRESHOLD", "0.30"), ("TFIDF_MIN", "0.10")):
        monkeypatch.setenv(name, value)
    guards = []
    for module, name in (
        (dotenv, "load_dotenv"), (llm, "load_dotenv"),
        (make_blueprints, "load_dotenv"), (make_dataset, "load_dotenv"),
        (llm, "build_provider_pool"), (make_dataset, "build_provider_pool"),
        (make_dataset.GroqProvider, "_init_client"), (make_dataset.GeminiProvider, "_init_client"),
        (make_dataset.GroqProvider, "generate"), (make_dataset.GeminiProvider, "generate"),
        (socket, "create_connection"), (socket, "getaddrinfo"),
        (socket.socket, "connect"), (socket.socket, "connect_ex"), (socket.socket, "sendto"),
    ):
        guard = Mock(side_effect=forbidden)
        monkeypatch.setattr(module, name, guard)
        guards.append(guard)

    def fake_nlp():
        return SimpleNamespace(ready=False, extract=lambda prompt: {"ENTITY": [], "ROLE": [], "FIELD": []})

    monkeypatch.setattr(evaluate, "SpecNLP", fake_nlp)
    monkeypatch.setattr(llm, "SpecNLP", fake_nlp)
    blueprint = BlueprintWrapper.model_validate({
        "id": "library", "aliases": ["library management"],
        "spec": {"app_name": "LibraryApp", "theme": "midnight", "roles": ["admin"],
                 "entities": [{"name": "Author", "fields": [{"name": "name", "type": "text"}],
                               "permissions": {"admin": "crud"}}]},
    })
    monkeypatch.setattr(evaluate, "load_blueprints", lambda: {"library": blueprint})
    temporary_directory = evaluate.tempfile.TemporaryDirectory

    def test_workspace(*args, **kwargs):
        return temporary_directory(*args, dir=tmp_path, **kwargs)

    monkeypatch.setattr(evaluate.tempfile, "TemporaryDirectory", test_workspace)

    def isolated_call(original):
        def temporary_generation(**kwargs):
            for name in ("cache_dir", "candidates_dir", "stats_file"):
                assert pathlib.Path(kwargs[name]).resolve().is_relative_to(tmp_path.resolve())
            assert kwargs["providers"]
            assert all(isinstance(provider, MockEvalProvider) for provider in kwargs["providers"])
            return original(**kwargs)
        return temporary_generation

    for name in ("generate_spec", "_generate_full_spec"):
        monkeypatch.setattr(evaluate, name, isolated_call(getattr(evaluate, name)))
    yield
    for guard in guards:
        guard.assert_not_called()


@pytest.fixture
def sample_test_prompts(tmp_path):
    data_file = tmp_path / "test.jsonl"
    prompts = [
        {"prompt": "A simple library catalog for books and authors.", "theme": "midnight", "domain": "library"},
        {"prompt": "Gym membership and fitness class booking system.", "theme": "forest", "domain": "gym"},
        {"prompt": "Hospital patient records and doctor appointments.", "theme": "ocean", "domain": "clinic"},
    ]
    with open(data_file, "w", encoding="utf-8") as f:
        for p in prompts:
            f.write(json.dumps(p) + "\n")
    return data_file


def test_load_test_prompts(sample_test_prompts):
    prompts = load_test_prompts(sample_test_prompts)
    assert len(prompts) == 3

    sampled = load_test_prompts(sample_test_prompts, sample_size=2, seed=42)
    assert len(sampled) == 2
    assert sampled == load_test_prompts(sample_test_prompts, sample_size=2, seed=42)
    assert sampled != prompts[:2]
    assert all(record in prompts for record in sampled)


def test_load_test_prompts_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_test_prompts(tmp_path / "nonexistent.jsonl")


def test_mock_eval_provider_generation():
    provider = MockEvalProvider("mock_test")

    # Patch request
    patch_resp = provider.generate(
        system='Output JSON with an "ops" list containing at most 20 patch operations',
        user="Add a new role called supervisor",
    )
    patch_data = json.loads(patch_resp)
    assert "ops" in patch_data
    assert provider.last_tokens == 150

    # Full spec request
    spec_resp = provider.generate(
        system="Generate an AppSpec",
        user="Manage a library with books, authors, and loans.",
    )
    spec_data = json.loads(spec_resp)
    assert spec_data["app_name"] == "GeneratedMockApp"
    assert "entities" in spec_data
    assert provider.last_tokens == 750


@pytest.mark.parametrize("mode", ["groq_only", "tfidf_only", "full_engine"])
def test_evaluate_sample_modes(tmp_path, mode):
    blueprints = {}
    provider = MockEvalProvider("mock_test", blueprints=blueprints)
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"

    res_groq = evaluate_sample(
        prompt="School management system for teachers and students.",
        theme="midnight",
        mode=mode,
        blueprints=blueprints,
        nlp=None,
        providers=[provider],
        cache_dir=cache_dir,
        stats_file=stats_file,
        candidates_dir=tmp_path / "candidates",
    )
    assert res_groq["valid"] is True
    assert res_groq["source"] == "groq"
    assert res_groq["tokens"] > 0
    assert res_groq["latency"] >= 0.0
    assert res_groq["evaluation_kind"] == "mock"
    assert res_groq["token_usage"] == "synthetic"
    assert list((tmp_path / "candidates").glob("*.json"))


def test_run_benchmark_and_formatting(sample_test_prompts, tmp_path):
    test_cases = load_test_prompts(sample_test_prompts, sample_size=2)
    provider = MockEvalProvider("mock_test")
    cache_dir = tmp_path / "cache"
    stats_file = tmp_path / "stats.jsonl"

    results = run_benchmark(
        modes=["groq_only"],
        test_cases=test_cases,
        blueprints={},
        nlp=None,
        providers=[provider],
        cache_dir=cache_dir,
        stats_file=stats_file,
        candidates_dir=tmp_path / "candidates",
    )

    assert "groq_only" in results
    res = results["groq_only"]
    assert res["total"] == 2
    assert res["valid_count"] == 2
    assert res["valid_rate"] == 100.0
    assert res["total_tokens"] > 0

    table = format_benchmark_table(results)
    assert "| Pipeline Mode |" in table
    assert "**groq_only**" in table
    assert "100.0%" in table


def test_record_benchmark_stats(tmp_path):
    stats_file = tmp_path / "stats.jsonl"
    results = {
        "full_engine": {
            "evaluation_kind": "mock",
            "token_usage": "synthetic",
            "total": 10,
            "valid_count": 10,
            "valid_rate": 100.0,
            "zero_groq_count": 8,
            "zero_groq_rate": 80.0,
            "total_tokens": 1200,
            "avg_tokens": 120.0,
            "avg_latency": 0.12,
            "sources": {"blueprint": 8, "blueprint+patch": 2},
        }
    }
    record_benchmark_stats(stats_file, results)
    assert stats_file.is_file()

    lines = stats_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["type"] == "benchmark_evaluation"
    assert data["results"]["full_engine"]["valid_rate"] == 100.0
    assert data["results"]["full_engine"]["evaluation_kind"] == "mock"
    assert data["results"]["full_engine"]["token_usage"] == "synthetic"


def test_cli_execution(sample_test_prompts, tmp_path):
    stats_file = tmp_path / "stats.jsonl"
    out_json = tmp_path / "results.json"
    cache_dir = tmp_path / "cache"

    test_args = [
        "evaluate.py",
        "--mode", "groq_only",
        "--sample", "2",
        "--test-file", str(sample_test_prompts),
        "--stats-file", str(stats_file),
        "--cache-dir", str(cache_dir),
        "--output-json", str(out_json),
        "--mock",
    ]

    with patch.object(sys, "argv", test_args):
        ret = main(candidates_dir=tmp_path / "candidates")
        assert ret == 0

    assert out_json.is_file()
    out_data = json.loads(out_json.read_text(encoding="utf-8"))
    assert "groq_only" in out_data
    assert out_data["groq_only"]["evaluation_kind"] == "mock"
    assert out_data["groq_only"]["token_usage"] == "synthetic"



@pytest.fixture
def routing_blueprints():
    from scripts import evaluate

    blueprints = evaluate.load_blueprints()
    # A broader retrieval document gives a medium TF-IDF match for "library",
    # while the supplied classifier can still confidently choose that domain.
    blueprints["library"].aliases.append(
        "accounting finance logistics shipments payments vendors inventory personnel payroll recruitment "
        "onboarding contracts budgets invoices suppliers warehouses products customers reporting analytics "
        "auditing reservations appointments deliveries locations territories equipment maintenance purchases "
        "refunds expenses currencies transactions balances forecasts taxation departments schedules attendance "
        "approvals reimbursements benefits insurance billing settlements compliance procurement manufacturing distribution"
    )
    return blueprints


def test_tfidf_does_not_initialize_or_run_trained_nlp(tmp_path, monkeypatch, routing_blueprints):
    from unittest.mock import Mock
    from generator import llm
    from scripts import evaluate

    blocked = Mock(side_effect=lambda *a, **k: pytest.fail("Trained NLP reached in TF-IDF mode"))
    monkeypatch.setattr(evaluate, "SpecNLP", blocked)
    monkeypatch.setattr(llm, "SpecNLP", blocked)
    nlp = Mock()
    nlp.classify = blocked
    nlp.extract = blocked
    retrieval = Mock(wraps=llm.TfidfFallback)
    monkeypatch.setattr(llm, "TfidfFallback", retrieval)
    result = evaluate_sample(
        "library", "midnight", "tfidf_only", routing_blueprints, nlp,
        [MockEvalProvider()], tmp_path / "old_cache", tmp_path / "stats.jsonl",
    )
    assert result["valid"] is True
    assert result["source"] == "blueprint+patch"
    retrieval.assert_called_once()
    blocked.assert_not_called()


def test_groq_only_bypasses_old_cache_and_retrieval(tmp_path, monkeypatch):
    import hashlib
    from unittest.mock import Mock
    from generator import llm
    from scripts import evaluate

    cache = tmp_path / "old_cache"
    spec = next(iter(evaluate.load_blueprints().values())).spec
    key = hashlib.sha256(json.dumps(["library", "midnight"]).encode()).hexdigest()
    cached = cache / f"{key}.json"
    llm._save_cached_spec(cached, spec)
    previous = cached.read_bytes()
    blocked = Mock(side_effect=lambda *a, **k: pytest.fail("Routing reached in Groq-only mode"))
    monkeypatch.setattr(llm, "SpecNLP", blocked)
    monkeypatch.setattr(llm, "TfidfFallback", blocked)
    monkeypatch.setattr(llm, "load_blueprints", blocked)
    provider = MockEvalProvider()
    result = evaluate_sample(
        "library", "midnight", "groq_only", evaluate.load_blueprints(), object(),
        [provider], cache, tmp_path / "stats.jsonl",
    )
    assert result["valid"] is True
    assert result["source"] == "groq"
    assert len(provider.calls) == 1
    assert cached.read_bytes() == previous
    blocked.assert_not_called()


def test_modes_take_distinct_paths_and_full_engine_uses_supplied_nlp(tmp_path, monkeypatch, routing_blueprints):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from generator import llm
    from scripts import evaluate

    nlp = SimpleNamespace(
        ready=True, classify=Mock(return_value=("library", 1.0)),
        extract=Mock(return_value={"ENTITY": [], "ROLE": [], "FIELD": []}),
    )
    retrieval = Mock(wraps=llm.TfidfFallback)
    monkeypatch.setattr(llm, "TfidfFallback", retrieval)
    engine_call = Mock(wraps=evaluate.generate_spec)
    monkeypatch.setattr(evaluate, "generate_spec", engine_call)
    sources = []
    for mode in ("groq_only", "tfidf_only", "full_engine"):
        provider = MockEvalProvider()
        result = evaluate_sample(
            "library", "midnight", mode, routing_blueprints, nlp,
            [provider], tmp_path / "old_cache", tmp_path / "stats.jsonl",
        )
        assert result["valid"] is True
        sources.append(result["source"])
        if mode == "groq_only":
            retrieval.assert_not_called()
            engine_call.assert_not_called()
        if mode == "tfidf_only":
            retrieval.assert_called_once()
            nlp.classify.assert_not_called()
            nlp.extract.assert_not_called()
    assert sources == ["groq", "blueprint+patch", "blueprint"]
    assert engine_call.call_args.kwargs["nlp"] is nlp
    nlp.classify.assert_called_once_with("library")
    nlp.extract.assert_called_once_with("library")
    assert retrieval.call_count == 1


def test_repeated_cold_runs_do_not_reuse_caches(tmp_path):
    from types import SimpleNamespace

    provider = MockEvalProvider()
    old_cache = tmp_path / "user_cache"
    old_cache.mkdir()
    sentinel = old_cache / "existing.txt"
    sentinel.write_text("preserve this cache", encoding="utf-8")
    for _ in range(2):
        results = run_benchmark(
            ["full_engine"], [{"prompt": "library"}] * 2, {}, SimpleNamespace(ready=False),
            [provider], old_cache, tmp_path / "stats.jsonl",
        )
        assert results["full_engine"]["sources"] == {"groq": 2}
    assert len(provider.calls) == 4
    assert list(old_cache.iterdir()) == [sentinel]
    assert sentinel.read_text(encoding="utf-8") == "preserve this cache"
    assert not list(tmp_path.glob("appforge-eval-*"))


@pytest.mark.parametrize("mode", ["groq_only", "tfidf_only"])
def test_cli_baseline_does_not_initialize_trained_nlp(mode, sample_test_prompts, tmp_path, monkeypatch):
    from unittest.mock import Mock
    from generator import llm
    from scripts import evaluate

    blocked = Mock(side_effect=lambda *a, **k: pytest.fail("Baseline loaded trained NLP"))
    monkeypatch.setattr(evaluate, "SpecNLP", blocked)
    monkeypatch.setattr(llm, "SpecNLP", blocked)
    monkeypatch.setattr(sys, "argv", [
        "evaluate.py", "--mode", mode, "--mock", "--test-file", str(sample_test_prompts),
        "--stats-file", str(tmp_path / "stats.jsonl"), "--cache-dir", str(tmp_path / "user_cache"),
    ])
    assert main() == 0
    assert not (tmp_path / "user_cache").exists()
    blocked.assert_not_called()



def test_groq_only_initializes_pool_without_routing(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from generator import make_dataset

    provider = MockEvalProvider()
    pool = Mock(return_value=[provider])
    monkeypatch.setattr(make_dataset, "build_provider_pool", pool)
    result = evaluate_sample(
        "library", "midnight", "groq_only", {}, object(), None,
        tmp_path / "user_cache", tmp_path / "stats.jsonl",
    )
    assert result["valid"] is True
    assert result["source"] == "groq"
    assert len(provider.calls) == 1
    pool.assert_called_once_with()


@pytest.mark.parametrize("mock", [True, False])
@pytest.mark.parametrize("fails", [True, False])
def test_sample_labels_include_failures(tmp_path, monkeypatch, mock, fails):
    from scripts import evaluate

    spec = next(iter(evaluate.load_blueprints().values())).spec

    def fake_generation(**kwargs):
        if fails:
            raise evaluate.SpecError("invalid fake response")
        return spec, {"source": "groq", "total_tokens": 188}

    monkeypatch.setattr(evaluate, "generate_spec", fake_generation)
    result = evaluate_sample(
        "library", "midnight", "full_engine", {}, object(),
        [MockEvalProvider()] if mock else [object()],
        tmp_path / "cache", tmp_path / "stats.jsonl",
    )
    assert result["evaluation_kind"] == ("mock" if mock else "live")
    assert result["token_usage"] == ("synthetic" if mock else "reported")
    assert result["valid"] is not fails
    assert result["source"] == ("failed" if fails else "groq")


def test_mixed_sources_separate_tier1_cache_and_legacy_metrics(tmp_path, monkeypatch):
    from scripts import evaluate

    samples = iter([
        {"valid": True, "source": "blueprint", "tokens": 0, "latency": 0.1},
        {"valid": True, "source": "blueprint+patch", "tokens": 150, "latency": 0.2},
        {"valid": True, "source": "groq", "tokens": 750, "latency": 0.3},
        {"valid": True, "source": "cache", "tokens": 0, "latency": 0.1},
        {"valid": False, "source": "failed", "tokens": 0, "latency": 0.3},
    ])
    monkeypatch.setattr(evaluate, "evaluate_sample", lambda **kwargs: next(samples))
    results = run_benchmark(
        ["full_engine"], [{"prompt": "controlled"}] * 5, {}, None,
        [MockEvalProvider()], tmp_path / "cache", tmp_path / "stats.jsonl",
    )
    data = results["full_engine"]
    assert data["total"] == 5
    assert data["valid_count"] == 4
    assert data["valid_rate"] == 80.0
    assert data["tier1_count"] == 1
    assert data["tier1_rate"] == 20.0
    assert data["cache_hit_count"] == 1
    assert data["cache_hit_rate"] == 20.0
    assert data["zero_groq_count"] == 2
    assert data["zero_groq_rate"] == 40.0
    assert data["sources"] == {"blueprint": 1, "blueprint+patch": 1, "groq": 1, "cache": 1, "failed": 1}
    assert data["total_tokens"] == 900
    assert data["avg_tokens"] == 180.0
    assert data["avg_latency"] == 0.2
    assert data["evaluation_kind"] == "mock"
    assert data["token_usage"] == "synthetic"
    assert data["valid_target_met"] is False
    assert data["tier1_target_met"] is False
    table = format_benchmark_table(results)
    assert "Tier-1 Blueprint % (>= 50%)" in table
    assert "Cache Hits %" in table
    assert "| mock | 5 | 80.0% | MISSED | 20.0% | MISSED | 20.0% | 40.0% |" in table
    assert "180.0 (synthetic)" in table
    assert "Legacy Zero-Groq counts blueprint + cache" in table
    assert "do not measure real-provider savings" in table


@pytest.mark.parametrize(
    "valid_count,tier1_count,valid_met,tier1_met",
    [(95, 49, True, False), (90, 50, False, True), (95, 50, True, True)],
)
def test_targets_are_reported_independently(
    tmp_path, monkeypatch, capsys, caplog, valid_count, tier1_count, valid_met, tier1_met,
):
    import logging
    from scripts import evaluate

    sources = (["blueprint"] * tier1_count + ["groq"] * (valid_count - tier1_count)
               + ["failed"] * (100 - valid_count))
    samples = iter({"valid": source != "failed", "source": source, "tokens": 0, "latency": 0.0}
                   for source in sources)
    monkeypatch.setattr(evaluate, "evaluate_sample", lambda **kwargs: next(samples))
    results = run_benchmark(
        ["full_engine"], [{"prompt": "controlled"}] * 100, {}, None,
        [MockEvalProvider()], tmp_path / "cache", tmp_path / "stats.jsonl",
    )
    data = results["full_engine"]
    assert data["valid_target_met"] is valid_met
    assert data["tier1_target_met"] is tier1_met
    # Exercise CLI reporting with precomputed fake outcomes, without a benchmark.
    monkeypatch.setattr(evaluate, "run_benchmark", lambda **kwargs: results)
    prompts = tmp_path / "prompts.jsonl"
    prompts.write_text('{"prompt": "controlled"}\n', encoding="utf-8")
    output = tmp_path / "results.json"
    stats = tmp_path / "stats.jsonl"
    monkeypatch.setattr(sys, "argv", [
        "evaluate.py", "--mode", "full_engine", "--mock", "--test-file", str(prompts),
        "--stats-file", str(stats), "--output-json", str(output),
    ])
    with caplog.at_level(logging.INFO, logger="evaluate"):
        assert main() == 0
    printed = capsys.readouterr().out
    assert "(mock; synthetic tokens)" in printed
    assert f"{float(valid_count)}% | {'MET' if valid_met else 'MISSED'} |" in printed
    assert f"{float(tier1_count)}% | {'MET' if tier1_met else 'MISSED'} |" in printed
    for name, met in (("Eventual valid-spec rate", valid_met), ("Tier-1 blueprint rate", tier1_met)):
        assert f"[mock full_engine] Target {'met' if met else 'missed'}: {name}" in caplog.text
    saved = json.loads(output.read_text(encoding="utf-8"))
    metadata = saved.pop("metadata")
    assert saved == results
    summary = json.loads(stats.read_text(encoding="utf-8"))
    assert summary["results"] == results
    assert summary["metadata"] == metadata



def test_seeded_sampling_is_repeatable_and_changes_selection(tmp_path):
    records = [{"prompt": f"case_{index}"} for index in range(20)]
    dataset = tmp_path / "prompts.jsonl"
    dataset.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    first = load_test_prompts(dataset, sample_size=5, seed=7)
    repeated = load_test_prompts(dataset, sample_size=5, seed=7)
    changed = load_test_prompts(dataset, sample_size=5, seed=11)
    assert first == repeated
    assert first != records[:5]
    assert {record["prompt"] for record in first} != {record["prompt"] for record in changed}
    assert len({record["prompt"] for record in first}) == 5
    assert all(record in records for record in first + changed)
    # Asking for more rows than available still reports the actual population.
    assert len(load_test_prompts(dataset, sample_size=50, seed=7)) == 20
    assert load_test_prompts(dataset, seed=7) == records


def test_cli_compares_identical_ordered_samples_and_saves_run_metadata(tmp_path, monkeypatch):
    import hashlib
    from scripts import evaluate

    dataset = tmp_path / "prompts.jsonl"
    dataset_bytes = b"".join(
        json.dumps({"prompt": f"case_{index}", "theme": "midnight"}).encode() + b"\r\n"
        for index in range(20)
    )
    dataset.write_bytes(dataset_bytes)
    monkeypatch.setattr(evaluate, "_git_state", lambda: {"commit": "test-head", "dirty": True})
    calls = []

    def fake_sample(**kwargs):
        calls.append((kwargs["mode"], kwargs["prompt"], kwargs["theme"]))
        return {"valid": True, "source": "blueprint", "tokens": 0, "latency": 0.0}

    monkeypatch.setattr(evaluate, "evaluate_sample", fake_sample)
    ordered_runs = []
    run_ids = []
    stats = tmp_path / "stats.jsonl"
    for index, seed in enumerate((7, 7, 11)):
        calls.clear()
        output = tmp_path / f"results_{index}.json"
        monkeypatch.setattr(sys, "argv", [
            "evaluate.py", "--mode", "all", "--mock", "--sample", "5", "--seed", str(seed),
            "--test-file", str(dataset), "--output-json", str(output), "--stats-file", str(stats),
        ])
        assert main() == 0
        orders = [[(prompt, theme) for mode, prompt, theme in calls if mode == selected]
                  for selected in ("groq_only", "tfidf_only", "full_engine")]
        assert orders[0] == orders[1] == orders[2]
        assert len(orders[0]) == 5
        ordered_runs.append(orders[0])
        saved = json.loads(output.read_text(encoding="utf-8"))
        metadata = saved["metadata"]
        assert metadata["seed"] == seed
        assert metadata["sample_count"] == 5
        assert metadata["dataset_sha256"] == hashlib.sha256(dataset_bytes).hexdigest()
        assert metadata["evaluation_kind"] == "mock"
        assert metadata["token_usage"] == "synthetic"
        assert metadata["git"] == {"commit": "test-head", "dirty": True}
        assert metadata["cache_policy"] == "cold: fresh temporary cache per sample; user cache paths untouched"
        assert all(saved[mode]["total"] == metadata["sample_count"]
                   for mode in ("groq_only", "tfidf_only", "full_engine"))
        summaries = [json.loads(line) for line in stats.read_text(encoding="utf-8").splitlines()]
        assert summaries[-1]["metadata"] == metadata
        assert summaries[-1]["timestamp"] == metadata["timestamp"]
        run_ids.append(metadata["run_id"])
    assert ordered_runs[0] == ordered_runs[1]
    assert ordered_runs[0] != ordered_runs[2]
    assert len(set(run_ids)) == 3
    assert dataset.read_bytes() == dataset_bytes


@pytest.mark.parametrize("mock", [True, False])
def test_run_metadata_contains_only_run_identifiers(tmp_path, monkeypatch, mock):
    import hashlib
    import uuid
    from datetime import datetime, timezone
    from scripts import evaluate

    monkeypatch.setattr(evaluate, "_git_state", lambda: {"commit": "unknown", "dirty": "unknown"})
    dataset_bytes = '{"prompt":"OnlyInDataset\u00e9"}\r\n'.encode("utf-8")
    providers = [MockEvalProvider()] if mock else None
    first = evaluate._run_metadata(dataset_bytes, 17, 2, providers)
    second = evaluate._run_metadata(dataset_bytes, 17, 2, providers)
    assert uuid.UUID(first["run_id"]).version == 4
    assert first["run_id"] != second["run_id"]
    assert datetime.fromisoformat(first["timestamp"]).tzinfo == timezone.utc
    assert first["evaluation_kind"] == ("mock" if mock else "live")
    assert first["token_usage"] == ("synthetic" if mock else "reported")
    assert first["seed"] == 17
    assert first["sample_count"] == 2
    assert first["dataset_sha256"] == hashlib.sha256(dataset_bytes).hexdigest()
    assert first["git"] == {"commit": "unknown", "dirty": "unknown"}
    assert "uncommitted code is not identified" in first["git_commit_scope"]
    assert set(first) == {"run_id", "timestamp", "evaluation_kind", "token_usage", "seed", "sample_count",
                          "dataset_sha256", "git", "git_commit_scope", "cache_policy"}
    assert "OnlyInDataset" not in json.dumps(first)


@pytest.mark.parametrize("dirty", [True, False])
def test_git_state_records_head_and_dirty_status_separately(monkeypatch, dirty):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from scripts import evaluate

    runner = Mock(side_effect=[SimpleNamespace(stdout="abc123\n"),
                               SimpleNamespace(stdout=" M scripts/evaluate.py\n" if dirty else "")])
    monkeypatch.setattr(evaluate.subprocess, "run", runner)
    assert evaluate._git_state() == {"commit": "abc123", "dirty": dirty}
    assert runner.call_args_list[0].args[0] == ["git", "rev-parse", "HEAD"]
    assert runner.call_args_list[1].args[0] == ["git", "status", "--porcelain"]
    assert all(call.kwargs["cwd"] == evaluate._ROOT for call in runner.call_args_list)
    assert all(call.kwargs["timeout"] == 5 for call in runner.call_args_list)


@pytest.mark.parametrize("failure", ["missing", "nonzero", "timeout"])
def test_git_state_is_unknown_when_unavailable(monkeypatch, failure):
    from unittest.mock import Mock
    from scripts import evaluate

    errors = {
        "missing": FileNotFoundError("git unavailable"),
        "nonzero": evaluate.subprocess.CalledProcessError(128, ["git"]),
        "timeout": evaluate.subprocess.TimeoutExpired(["git"], 5),
    }
    monkeypatch.setattr(evaluate.subprocess, "run", Mock(side_effect=errors[failure]))
    assert evaluate._git_state() == {"commit": "unknown", "dirty": "unknown"}


def test_existing_output_is_refused_before_evaluation(tmp_path, monkeypatch, capsys):
    from unittest.mock import Mock
    from scripts import evaluate

    output = tmp_path / "results.json"
    original = b'{"preserve": true}\n'
    output.write_bytes(original)
    blocked = Mock(side_effect=lambda *a, **k: pytest.fail("Evaluation started before overwrite check"))
    for name in ("run_benchmark", "load_blueprints", "SpecNLP", "_run_metadata"):
        monkeypatch.setattr(evaluate, name, blocked)
    stats = tmp_path / "stats.jsonl"
    monkeypatch.setattr(sys, "argv", [
        "evaluate.py", "--mock", "--output-json", str(output),
        "--test-file", str(tmp_path / "missing.jsonl"), "--stats-file", str(stats),
    ])
    with pytest.raises(SystemExit) as raised:
        main()
    assert raised.value.code == 2
    assert "Output JSON already exists" in capsys.readouterr().err
    assert output.read_bytes() == original
    assert not stats.exists()
    blocked.assert_not_called()


def test_output_created_during_evaluation_is_not_overwritten(sample_test_prompts, tmp_path, monkeypatch):
    from scripts import evaluate

    output = tmp_path / "results.json"
    original = b'{"created_elsewhere": true}\n'

    def fake_results(**kwargs):
        output.write_bytes(original)
        return {}

    monkeypatch.setattr(evaluate, "run_benchmark", fake_results)
    monkeypatch.setattr(sys, "argv", [
        "evaluate.py", "--mock", "--mode", "groq_only", "--test-file", str(sample_test_prompts),
        "--output-json", str(output), "--stats-file", str(tmp_path / "stats.jsonl"),
    ])
    assert main() == 1
    assert output.read_bytes() == original


@pytest.mark.parametrize("failed_field", ["commit", "dirty"])
def test_git_state_preserves_each_available_field(monkeypatch, failed_field):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from scripts import evaluate

    error = evaluate.subprocess.CalledProcessError(128, ["git"])
    responses = [error if failed_field == "commit" else SimpleNamespace(stdout="abc123\n"),
                 error if failed_field == "dirty" else SimpleNamespace(stdout=" M scripts/evaluate.py\n")]
    monkeypatch.setattr(evaluate.subprocess, "run", Mock(side_effect=responses))
    assert evaluate._git_state() == {
        "commit": "unknown" if failed_field == "commit" else "abc123",
        "dirty": "unknown" if failed_field == "dirty" else True,
    }


class UsageEvalProvider(MockEvalProvider):
    """Scripted responses with optional usage; never constructs a real client."""
    def __init__(self, responses):
        super().__init__("mock_usage")
        self.responses = iter(responses)
        self.on_response = None

    def generate(self, system, user, max_tokens=4000, messages=None, model=None):
        self.last_tokens = None
        self.calls.append({"system": system, "user": user, "model": model})
        response, tokens = next(self.responses)
        self.last_tokens = tokens
        if isinstance(response, Exception):
            raise response
        if self.on_response is not None:
            self.on_response()
        return response


@pytest.mark.parametrize("usage,expected,status", [
    ([188, 188, 188], 564, "complete"),
    ([0, 0, 0], 0, "complete"),
    ([None, None, None], None, "unknown"),
    ([188, None, 188], 376, "partial"),
])
def test_exhausted_generation_recovers_own_reported_usage(tmp_path, usage, expected, status):
    provider = UsageEvalProvider([("{}", tokens) for tokens in usage])
    stats = tmp_path / "stats.jsonl"
    result = evaluate_sample(
        "custom app", "midnight", "groq_only", {}, object(), [provider],
        tmp_path / "cache", stats,
    )
    assert result["valid"] is False
    assert result["source"] == "failed"
    assert len(provider.calls) == 3
    assert result["tokens"] == expected
    assert result["token_accounting"] == status
    assert result["evaluation_kind"] == "mock"
    assert result["token_usage"] == "synthetic"
    records = [json.loads(line) for line in stats.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1
    assert records[0]["total_tokens"] == sum(tokens for tokens in usage if tokens is not None)
    assert records[0]["usage_complete"] is (status == "complete")


@pytest.mark.parametrize("patch_usage,failure,expected,status", [
    (188, "invalid", 308, "complete"),
    (188, "provider", 188, "partial"),
    (None, "invalid", 120, "partial"),
    (None, "provider", None, "unknown"),
])
def test_failed_patch_usage_is_already_in_full_failure_total(tmp_path, patch_usage, failure, expected, status):
    from types import SimpleNamespace
    from scripts import evaluate

    responses = [("not JSON", patch_usage)]
    responses += [("{}", 40)] * 3 if failure == "invalid" else [(RuntimeError("unavailable"), None)]
    provider = UsageEvalProvider(responses)
    nlp = SimpleNamespace(ready=True, classify=lambda prompt: ("library", 0.5),
                          extract=lambda prompt: {"ENTITY": [], "ROLE": [], "FIELD": []})
    result = evaluate_sample(
        "library, add notes to each Author", "midnight", "full_engine", evaluate.load_blueprints(),
        nlp, [provider], tmp_path / "cache", tmp_path / "stats.jsonl",
    )
    assert result["valid"] is False
    assert len(provider.calls) == (4 if failure == "invalid" else 2)
    assert result["tokens"] == expected
    assert result["token_accounting"] == status
    assert result["token_usage"] == "synthetic"


def test_failure_before_provider_call_does_not_read_shared_history(tmp_path, monkeypatch):
    stats = tmp_path / "shared_stats.jsonl"
    historical = '{"source":"failed","total_tokens":999999,"usage_complete":true}\n'
    stats.write_text(historical, encoding="utf-8")
    original_read = pathlib.Path.read_text

    def isolated_read(path, *args, **kwargs):
        assert path.resolve() != stats.resolve(), "Shared historical stats must not be read"
        return original_read(path, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", isolated_read)
    provider = UsageEvalProvider([])
    result = evaluate_sample(
        "", "midnight", "full_engine", {}, object(), [provider],
        tmp_path / "cache", stats,
    )
    assert provider.calls == []
    assert result["valid"] is False
    # No local usage record exists; lack of a record is not measured zero.
    assert result["tokens"] is None
    assert result["token_accounting"] == "unknown"
    assert original_read(stats, encoding="utf-8") == historical


def test_successful_generation_with_missing_usage_is_not_measured_zero(tmp_path):
    from scripts import evaluate

    spec = next(iter(evaluate.load_blueprints().values())).spec
    provider = UsageEvalProvider([(json.dumps(spec.model_dump()), None)])
    result = evaluate_sample(
        "library", "midnight", "groq_only", {}, object(), [provider],
        tmp_path / "cache", tmp_path / "stats.jsonl",
    )
    assert result["valid"] is True
    assert len(provider.calls) == 1
    assert result["tokens"] is None
    assert result["token_accounting"] == "unknown"
    assert result["token_usage"] == "synthetic"


def test_cumulative_failure_records_are_not_added_together(tmp_path, monkeypatch):
    from generator import llm
    from scripts import evaluate

    provider = UsageEvalProvider([("{}", 30)] * 3)
    full_generation = evaluate._generate_full_spec
    private_paths = []

    def capture_stats(**kwargs):
        private_paths.append(kwargs["stats_file"])

        def cumulative_record():
            llm._append_stats(kwargs["stats_file"], {
                "source": "failed", "total_tokens": len(provider.calls) * 30,
                "usage_complete": True,
                "timestamp": "same-for-all-records",
            })
        provider.on_response = cumulative_record
        return full_generation(**kwargs)

    monkeypatch.setattr(evaluate, "_generate_full_spec", capture_stats)
    shared = tmp_path / "shared.jsonl"
    results = []
    for _ in range(2):
        provider.responses = iter([("{}", 30)] * 3)
        provider.calls.clear()
        results.append(evaluate_sample(
            "custom app", "midnight", "groq_only", {}, object(), [provider],
            tmp_path / "cache", shared,
        ))
    assert all(result["tokens"] == 90 for result in results)
    assert all(result["token_accounting"] == "complete" for result in results)
    assert len(set(private_paths)) == 2
    assert all(path != shared and not path.exists() for path in private_paths)
    records = [json.loads(line) for line in shared.read_text(encoding="utf-8").splitlines()]
    assert [record["total_tokens"] for record in records] == [30, 60, 90, 90] * 2


def test_summary_keeps_all_samples_and_marks_partial_usage(tmp_path, monkeypatch):
    from scripts import evaluate

    samples = iter([
        {"valid": True, "source": "groq", "tokens": 100, "token_accounting": "complete", "latency": 0.0},
        {"valid": False, "source": "failed", "tokens": 188, "token_accounting": "partial", "latency": 0.0},
        {"valid": False, "source": "failed", "tokens": None, "token_accounting": "unknown", "latency": 0.0},
        {"valid": True, "source": "blueprint", "tokens": 0, "token_accounting": "complete", "latency": 0.0},
    ])
    monkeypatch.setattr(evaluate, "evaluate_sample", lambda **kwargs: next(samples))
    results = run_benchmark(
        ["full_engine"], [{"prompt": "controlled"}] * 4, {}, object(), [MockEvalProvider()],
        tmp_path / "cache", tmp_path / "stats.jsonl",
    )
    data = results["full_engine"]
    assert data["total"] == 4
    assert data["valid_rate"] == 50.0
    assert data["tier1_rate"] == 25.0
    assert data["total_tokens"] is None
    assert data["avg_tokens"] is None
    assert data["known_total_tokens"] == 288
    assert data["known_avg_tokens"] == 72.0
    assert data["token_accounting"] == "partial"
    assert data["token_accounting_counts"] == {"complete": 2, "partial": 1, "unknown": 1}
    assert data["token_usage"] == "synthetic"
    table = format_benchmark_table(results)
    assert ">=72.0 (lower bound) (synthetic) | partial" in table
    assert "unknown usage is not measured zero" in table
    stats = tmp_path / "summary.jsonl"
    record_benchmark_stats(stats, results)
    assert json.loads(stats.read_text(encoding="utf-8"))["results"] == results


def test_summary_with_only_unknown_usage_has_no_measured_total(tmp_path, monkeypatch):
    from scripts import evaluate

    monkeypatch.setattr(evaluate, "evaluate_sample", lambda **kwargs: {
        "valid": False, "source": "failed", "tokens": None, "token_accounting": "unknown", "latency": 0.0,
    })
    results = run_benchmark(
        ["groq_only"], [{"prompt": "controlled"}], {}, object(), [MockEvalProvider()],
        tmp_path / "cache", tmp_path / "stats.jsonl",
    )
    data = results["groq_only"]
    assert data["total"] == 1
    assert data["valid_rate"] == 0.0
    assert data["total_tokens"] is None
    assert data["avg_tokens"] is None
    assert data["known_total_tokens"] is None
    assert data["known_avg_tokens"] is None
    assert data["token_accounting"] == "unknown"
    assert data["token_accounting_counts"] == {"complete": 0, "partial": 0, "unknown": 1}
    assert "unknown (synthetic) | unknown" in format_benchmark_table(results)


def _mock_guard_targets():
    import socket
    import ssl
    import dotenv
    import dotenv.main
    from generator import llm, make_dataset

    return {
        "dotenv": (dotenv, "load_dotenv"),
        "dotenv_alias": (llm, "load_dotenv"),
        "dotenv_parser": (dotenv.main.DotEnv, "__init__"),
        "groq_constructor": (make_dataset.GroqProvider, "__init__"),
        "gemini_constructor": (make_dataset.GeminiProvider, "__init__"),
        "groq_call": (make_dataset.GroqProvider, "generate"),
        "gemini_call": (make_dataset.GeminiProvider, "generate"),
        "provider_pool": (llm, "build_provider_pool"),
        "network_connection": (socket, "create_connection"),
        "network_dns": (socket, "getaddrinfo"),
        "network_socket": (socket.socket, "connect"),
        "network_send": (socket.socket, "sendall"),
        "network_tls": (ssl.SSLSocket, "write"),
    }


@pytest.mark.parametrize("operation", list(_mock_guard_targets()))
def test_mock_cli_blocks_access_before_nlp_initialization(
    operation, sample_test_prompts, tmp_path, monkeypatch,
):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from scripts import evaluate

    target, name = _mock_guard_targets()[operation]
    dispatch = Mock(side_effect=AssertionError("Forbidden access reached dispatch"))
    monkeypatch.setattr(target, name, dispatch)
    attempted = []

    def initialize_nlp():
        with pytest.raises(RuntimeError, match="Offline mock evaluation blocked"):
            getattr(target, name)()
        attempted.append(operation)
        return SimpleNamespace(ready=False, ner_ready=False)

    monkeypatch.setattr(evaluate, "SpecNLP", initialize_nlp)
    monkeypatch.setattr(evaluate, "run_benchmark", lambda **kwargs: {})
    monkeypatch.setattr(sys, "argv", [
        "evaluate", "--mock", "--mode", "full_engine", "--test-file", str(sample_test_prompts),
        "--stats-file", str(tmp_path / "stats.jsonl"),
    ])
    assert main() == 0
    assert attempted == [operation]
    dispatch.assert_not_called()
    assert getattr(target, name) is dispatch


@pytest.mark.parametrize("failure_stage", [None, "nlp", "benchmark"])
def test_mock_cli_restores_guards_on_success_and_failure(
    failure_stage, sample_test_prompts, tmp_path, monkeypatch,
):
    from types import SimpleNamespace
    from scripts import evaluate

    originals = [(target, name, getattr(target, name)) for target, name in _mock_guard_targets().values()]

    def initialize_nlp():
        if failure_stage == "nlp":
            raise ValueError("NLP initialization failed")
        return SimpleNamespace(ready=False, ner_ready=False)

    def benchmark(**kwargs):
        if failure_stage == "benchmark":
            raise ValueError("Benchmark failed")
        return {}

    monkeypatch.setattr(evaluate, "SpecNLP", initialize_nlp)
    monkeypatch.setattr(evaluate, "run_benchmark", benchmark)
    monkeypatch.setattr(sys, "argv", [
        "evaluate", "--mock", "--test-file", str(sample_test_prompts),
        "--stats-file", str(tmp_path / "stats.jsonl"),
    ])
    if failure_stage is None:
        assert main() == 0
    else:
        with pytest.raises(ValueError, match="failed"):
            main()
    for target, name, original in originals:
        assert getattr(target, name) is original


def test_mock_cli_keeps_local_nlp_artifact_loading(sample_test_prompts, tmp_path, monkeypatch):
    import joblib
    import spacy
    from generator.nlp import SpecNLP as LocalSpecNLP
    from generator.retraining import artifact_hash
    from scripts import evaluate

    classifier_path = tmp_path / "classifier.joblib"
    joblib.dump({"local_artifact": True}, classifier_path)
    ner_path = tmp_path / "ner"
    ner = spacy.blank("en")
    ner.add_pipe("ner")
    ner.initialize()
    ner.to_disk(ner_path)
    loaded = []

    def initialize_nlp():
        nlp = LocalSpecNLP(clf_path=classifier_path, ner_path=ner_path,
                           clf_sha256=artifact_hash(classifier_path), ner_sha256=artifact_hash(ner_path))
        assert nlp.ready and nlp.ner_ready
        assert nlp.clf == {"local_artifact": True}
        assert "ner" in nlp.ner.pipe_names
        loaded.append(nlp)
        return nlp

    def benchmark(**kwargs):
        assert kwargs["nlp"] is loaded[0]
        return {}

    output = tmp_path / "results.json"
    monkeypatch.setattr(evaluate, "SpecNLP", initialize_nlp)
    monkeypatch.setattr(evaluate, "run_benchmark", benchmark)
    monkeypatch.setattr(sys, "argv", [
        "evaluate", "--mock", "--test-file", str(sample_test_prompts), "--output-json", str(output),
    ])
    assert main() == 0
    assert json.loads(output.read_text(encoding="utf-8"))["metadata"]["nlp"] == {
        "classifier_loaded": True, "ner_loaded": True, "ner_components": ["ner"],
    }


def test_mock_cli_default_stats_are_temporary(sample_test_prompts, tmp_path, monkeypatch):
    from scripts import evaluate

    paths = []

    def benchmark(**kwargs):
        path = kwargs["stats_file"]
        assert path.resolve().is_relative_to(tmp_path.resolve())
        assert not path.resolve().is_relative_to(evaluate._ROOT)
        paths.append(path)
        return {}

    monkeypatch.setattr(evaluate, "run_benchmark", benchmark)
    monkeypatch.setattr(sys, "argv", ["evaluate", "--mock", "--test-file", str(sample_test_prompts)])
    assert main() == 0
    assert len(paths) == 1 and not paths[0].parent.exists()


def test_live_cli_does_not_install_mock_guards(sample_test_prompts, tmp_path, monkeypatch):
    from scripts import evaluate

    originals = [(target, name, getattr(target, name)) for target, name in _mock_guard_targets().values()]

    def benchmark(**kwargs):
        assert kwargs["providers"] is None
        assert kwargs["stats_file"] == tmp_path / "data" / "stats.jsonl"
        for target, name, original in originals:
            assert getattr(target, name) is original
        return {}

    monkeypatch.setattr(evaluate, "_ROOT", tmp_path)
    monkeypatch.setattr(evaluate, "mock_offline", lambda: pytest.fail("Live mode entered mock guards"))
    monkeypatch.setattr(evaluate, "run_benchmark", benchmark)
    monkeypatch.setattr(sys, "argv", ["evaluate", "--test-file", str(sample_test_prompts)])
    assert main() == 0


@pytest.mark.parametrize("failure_tokens,success,expected,status", [
    (7, True, 18, "complete"), (None, True, 11, "partial"), (7, False, 7, "partial"),
])
def test_evaluator_fallback_usage_completeness(tmp_path, failure_tokens, success, expected, status):
    from scripts import evaluate
    spec = next(iter(evaluate.load_blueprints().values())).spec
    first = UsageEvalProvider([(RuntimeError("unavailable"), failure_tokens)])
    second = UsageEvalProvider([(json.dumps(spec.model_dump()), 11)] if success else [(RuntimeError("unavailable"), None)])
    result = evaluate_sample("custom catalog", "midnight", "groq_only", {}, object(), [first, second],
                             tmp_path / "cache", tmp_path / "stats")
    assert result["valid"] is success
    assert result["tokens"] == expected
    assert result["token_accounting"] == status
