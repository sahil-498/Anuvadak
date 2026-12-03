"""
scripts/evaluate.py
-------------------
Benchmark evaluation script for AppForge Spec Engine.
Compares pipeline configurations across test set prompts:
  1. Groq-only (LLM-only full spec generation)
  2. TF-IDF baseline (TF-IDF retrieval fallback over blueprints)
  3. Full Spec Engine (Domain classifier + NER + 3-tier routing + auto-repair)

Success metrics tracked:
  - Eventual valid-spec rate (target >= 95%, including failures)
  - Tier-1 blueprint rate (target >= 50%, excluding cache hits)
  - Separate cache-hit and legacy zero-Groq (blueprint + cache) rates
  - Provider tokens per request (synthetic for mock evaluations)
  - Latency and tier distribution (blueprint / patch / groq / cache)
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import logging
import os
import pathlib
import random
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import nullcontext
from datetime import datetime, timezone
from typing import Any
from types import SimpleNamespace

# Ensure project root is in sys.path
_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from generator.engine import TfidfFallback, auto_repair, load_blueprints
from generator.llm import SpecError, generate_spec, _generate_full_spec
from generator.make_dataset import LLMProvider
from generator.nlp import SpecNLP
from generator.spec_schema import AppSpec, BlueprintWrapper
from scripts.evaluation_offline import mock_offline

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("evaluate")
VALID_SPEC_TARGET = 95.0
TIER1_TARGET = 50.0


class MockEvalProvider(LLMProvider):
    """
    Deterministic mock provider for offline benchmarking.
    Returns valid specs or patch operations based on prompt/messages.
    """

    def __init__(self, name: str = "mock_groq", blueprints: dict[str, BlueprintWrapper] | None = None) -> None:
        self.name = name
        self.calls: list[dict[str, Any]] = []
        self.blueprints = blueprints or load_blueprints()
        self.last_tokens: int | None = None

    def generate(
        self,
        system: str,
        user: str,
        max_tokens: int = 4000,
        messages: list[dict[str, str]] | None = None,
        model: str | None = None,
    ) -> str:
        prompt_content = user
        if messages:
            prompt_content = " ".join(m.get("content", "") for m in messages)

        self.calls.append({"system": system, "user": user, "model": model})

        # Check if patch requested
        if '{"ops":' in system or "patch operations" in system.lower() or "ops" in user:
            self.last_tokens = 150
            return json.dumps({
                "ops": [
                    {"op": "add_role", "role": "supervisor"},
                    {"op": "add_field", "entity": "Author", "field": {"name": "notes", "type": "text"}}
                ]
            })

        # Full spec generation: find closest blueprint or use default
        matched_spec = None
        for bp_id, bp in self.blueprints.items():
            if bp_id.lower() in prompt_content.lower():
                matched_spec = bp.spec.model_dump()
                break

        if not matched_spec:
            # Fallback to library or first blueprint
            first_bp = next(iter(self.blueprints.values()))
            matched_spec = first_bp.spec.model_dump()

        res = copy.deepcopy(matched_spec)
        res["app_name"] = "GeneratedMockApp"
        self.last_tokens = 750
        return json.dumps(res)


def _evaluation_labels(providers: list[LLMProvider] | None) -> dict[str, str]:
    mock = bool(providers) and all(isinstance(provider, MockEvalProvider) for provider in providers)
    return {
        "evaluation_kind": "mock" if mock else "live",
        "token_usage": "synthetic" if mock else "reported",
    }


def load_test_prompts(
    filepath: pathlib.Path, sample_size: int | None = None, *, seed: int = 42,
) -> list[dict[str, Any]]:
    """Load JSONL test cases; positive sample limits select without replacement."""
    if not filepath.is_file():
        raise FileNotFoundError(f"Test dataset not found at {filepath}")
    return _sample_test_prompts(filepath.read_bytes(), sample_size, seed)


def _sample_test_prompts(dataset_bytes: bytes, sample_size: int | None, seed: int) -> list[dict[str, Any]]:
    # Parse and fingerprint the same byte snapshot when invoked by the CLI.
    records = []
    for line in io.StringIO(dataset_bytes.decode("utf-8"), newline=None):
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue

    if sample_size is not None and sample_size > 0:
        records = random.Random(seed).sample(records, min(sample_size, len(records)))

    return records


def _git_state() -> dict[str, Any]:
    """Identify HEAD and dirty status separately; never read credential values."""
    state: dict[str, Any] = {"commit": "unknown", "dirty": "unknown"}
    for field, command in (("commit", ["git", "rev-parse", "HEAD"]),
                           ("dirty", ["git", "status", "--porcelain"])):
        try:
            output = subprocess.run(
                command, cwd=_ROOT, capture_output=True, text=True, check=True, timeout=5,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            continue
        state[field] = (output or "unknown") if field == "commit" else bool(output)
    return state


def _run_metadata(
    dataset_bytes: bytes, seed: int, sample_count: int, providers: list[LLMProvider] | None,
) -> dict[str, Any]:
    return {
        "run_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **_evaluation_labels(providers),
        "seed": seed,
        "sample_count": sample_count,
        "dataset_sha256": hashlib.sha256(dataset_bytes).hexdigest(),
        "git": _git_state(),
        "git_commit_scope": "HEAD only; uncommitted code is not identified by this commit",
        "cache_policy": "cold: fresh temporary cache per sample; user cache paths untouched",
    }


def evaluate_sample(
    prompt: str,
    theme: str,
    mode: str,
    blueprints: dict[str, BlueprintWrapper],
    nlp: Any,
    providers: list[LLMProvider],
    cache_dir: pathlib.Path,
    stats_file: pathlib.Path,
    candidates_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Evaluate cold: never read or modify the legacy cache_dir argument.

    Each sample gets a disposable cache, including repeated prompts in one run.
    Candidates are disposable too unless an explicit output directory is supplied.
    """
    with tempfile.TemporaryDirectory(prefix=f"appforge-eval-{mode}-") as directory:
        workspace = pathlib.Path(directory)
        sample_stats = workspace / "stats.jsonl"
        result = _evaluate_sample(
            prompt, theme, mode, blueprints, nlp, providers,
            workspace / "cache", sample_stats,
            candidates_dir if candidates_dir is not None else workspace / "candidates",
        )
        # Preserve request stats by appending only this sample's private records.
        # Shared historical stats are never read to recover usage.
        try:
            if sample_stats.is_file():
                stats_file.parent.mkdir(parents=True, exist_ok=True)
                with stats_file.open("a", encoding="utf-8") as output:
                    output.write(sample_stats.read_text(encoding="utf-8"))
        except OSError:
            logger.warning("Could not append isolated sample statistics")
        return result


def _reported_usage(info: dict[str, Any]) -> dict[str, Any]:
    if info.get("source") in {"blueprint", "cache"}:
        return {"tokens": 0, "token_accounting": "complete"}
    tokens = info.get("total_tokens")
    if tokens is None:
        tokens = info.get("tokens")
    if type(tokens) is int and tokens >= 0:
        if info.get("usage_complete") is True:
            return {"tokens": tokens, "token_accounting": "complete"}
        if tokens > 0:
            return {"tokens": tokens, "token_accounting": "partial"}
    return {"tokens": None, "token_accounting": "unknown"}


def _failure_usage(sample_stats: pathlib.Path) -> dict[str, Any]:
    """Recover cumulative totals only from this invocation's isolated stats file."""
    reports = []
    malformed = False
    try:
        for line in sample_stats.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                malformed = True
                continue
            if isinstance(record, dict) and record.get("source"):
                reports.append(_reported_usage(record))
    except (OSError, UnicodeError):
        return {"tokens": None, "token_accounting": "unknown"}
    known = [report["tokens"] for report in reports if report["tokens"] is not None]
    if not known:
        return {"tokens": None, "token_accounting": "unknown"}
    # These are cumulative request totals, not additive per-call records.
    tokens = max(known)
    complete = (not malformed and reports[-1]["token_accounting"] == "complete"
                and reports[-1]["tokens"] == tokens)
    return {"tokens": tokens, "token_accounting": "complete" if complete else "partial"}


def _evaluate_sample(
    prompt: str,
    theme: str,
    mode: str,
    blueprints: dict[str, BlueprintWrapper],
    nlp: Any,
    providers: list[LLMProvider],
    cache_dir: pathlib.Path,
    stats_file: pathlib.Path,
    candidates_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Run a single test sample under the requested pipeline mode."""
    start_time = time.time()
    try:
        if mode == "groq_only":
            # Bypass routing and cache lookup entirely for the LLM-only baseline.
            if providers is None:
                from generator.make_dataset import build_provider_pool
                providers = build_provider_pool()
            cache_key = hashlib.sha256(json.dumps([prompt, theme], ensure_ascii=False).encode("utf-8")).hexdigest()
            spec, info = _generate_full_spec(
                prompt=prompt, theme=theme, providers=providers,
                candidates_dir=candidates_dir, cache_dir=cache_dir, stats_file=stats_file,
                cache_key=cache_key, confidence=None, uncovered_count=0, start_time=start_time,
            )
        elif mode == "tfidf_only":
            # TF-IDF baseline without classifier model
            spec, info = generate_spec(
                prompt=prompt,
                theme=theme,
                nlp=SimpleNamespace(ready=False),  # Unavailable NLP; never initialize trained models
                providers=providers,
                blueprints=blueprints,
                cache_dir=cache_dir,
                stats_file=stats_file,
                candidates_dir=candidates_dir,
            )
        elif mode == "full_engine":
            # Full 3-tier Spec Engine with trained models
            spec, info = generate_spec(
                prompt=prompt,
                theme=theme,
                nlp=nlp,
                providers=providers,
                blueprints=blueprints,
                cache_dir=cache_dir,
                stats_file=stats_file,
                candidates_dir=candidates_dir,
            )
        else:
            raise ValueError(f"Unknown mode: {mode}")

        latency = time.time() - start_time
        source = info.get("source", "unknown")

        # Validate spec schema
        is_valid = isinstance(spec, AppSpec)
        return {
            **_evaluation_labels(providers),
            "valid": is_valid,
            "source": source,
            **_reported_usage(info),
            "latency": latency,
            "error": None,
        }

    except Exception as exc:
        latency = time.time() - start_time
        return {
            **_evaluation_labels(providers),
            "valid": False,
            "source": "failed",
            **_failure_usage(stats_file),
            "latency": latency,
            "error": str(exc),
        }


def run_benchmark(
    modes: list[str],
    test_cases: list[dict[str, Any]],
    blueprints: dict[str, BlueprintWrapper],
    nlp: Any,
    providers: list[LLMProvider],
    cache_dir: pathlib.Path,
    stats_file: pathlib.Path,
    candidates_dir: pathlib.Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Run the benchmark across all selected modes."""
    results: dict[str, dict[str, Any]] = {}
    labels = _evaluation_labels(providers)

    for mode in modes:
        logger.info("Evaluating %s mode: %s (%d test cases)...", labels["evaluation_kind"], mode, len(test_cases))
        mode_cache_dir = cache_dir / mode

        samples_eval = []
        for idx, item in enumerate(test_cases, 1):
            prompt = item.get("prompt", "")
            theme = item.get("theme", "midnight")
            res = evaluate_sample(
                prompt=prompt,
                theme=theme,
                mode=mode,
                blueprints=blueprints,
                nlp=nlp,
                providers=providers,
                cache_dir=mode_cache_dir,
                stats_file=stats_file,
                candidates_dir=candidates_dir,
            )
            samples_eval.append(res)
            if idx % 10 == 0 or idx == len(test_cases):
                logger.info("  [%s %s] Processed %d/%d samples", labels["evaluation_kind"], mode, idx, len(test_cases))

        # Aggregate metrics
        total = len(samples_eval)
        valid_count = sum(1 for s in samples_eval if s["valid"])
        valid_rate = (valid_count / total * 100) if total > 0 else 0.0

        tier1_count = sum(1 for s in samples_eval if s["source"] == "blueprint")
        tier1_rate = (tier1_count / total * 100) if total > 0 else 0.0
        cache_hit_count = sum(1 for s in samples_eval if s["source"] == "cache")
        cache_hit_rate = (cache_hit_count / total * 100) if total > 0 else 0.0

        # Legacy metric includes cache service and is not the Tier-1 target.
        zero_groq_count = sum(1 for s in samples_eval if s["source"] in {"blueprint", "cache"})
        zero_groq_rate = (zero_groq_count / total * 100) if total > 0 else 0.0

        source_counts: dict[str, int] = {}
        for s in samples_eval:
            src = s["source"]
            source_counts[src] = source_counts.get(src, 0) + 1

        accounting_counts = {"complete": 0, "partial": 0, "unknown": 0}
        for sample in samples_eval:
            status = sample.get("token_accounting", "complete" if sample["tokens"] is not None else "unknown")
            accounting_counts[status] += 1
        known = [sample["tokens"] for sample in samples_eval if sample["tokens"] is not None]
        known_total_tokens = sum(known) if known else None
        known_avg_tokens = (known_total_tokens / total) if total and known else None
        complete = total > 0 and accounting_counts["complete"] == total
        token_accounting = "complete" if complete else ("partial" if known else "unknown")
        total_tokens = known_total_tokens if complete else None
        avg_tokens = known_avg_tokens if complete else None

        total_latency = sum(s["latency"] for s in samples_eval)
        avg_latency = (total_latency / total) if total > 0 else 0.0

        results[mode] = {
            **labels,
            "total": total,
            "valid_count": valid_count,
            "valid_rate": round(valid_rate, 2),
            "valid_target_met": valid_rate >= VALID_SPEC_TARGET,
            "tier1_count": tier1_count,
            "tier1_rate": round(tier1_rate, 2),
            "tier1_target_met": tier1_rate >= TIER1_TARGET,
            "cache_hit_count": cache_hit_count,
            "cache_hit_rate": round(cache_hit_rate, 2),
            "zero_groq_count": zero_groq_count,
            "zero_groq_rate": round(zero_groq_rate, 2),
            "sources": source_counts,
            "total_tokens": total_tokens,
            "avg_tokens": round(avg_tokens, 1) if avg_tokens is not None else None,
            "known_total_tokens": known_total_tokens,
            "known_avg_tokens": round(known_avg_tokens, 1) if known_avg_tokens is not None else None,
            "token_accounting": token_accounting,
            "token_accounting_counts": accounting_counts,
            "avg_latency": round(avg_latency, 3),
        }

    return results


def format_benchmark_table(results: dict[str, dict[str, Any]]) -> str:
    """Format evaluation benchmark comparison table as markdown."""
    lines = [
        f"| Pipeline Mode | Run | Samples | Eventual Valid Spec % (>= {VALID_SPEC_TARGET:g}%) | Valid Target | "
        f"Tier-1 Blueprint % (>= {TIER1_TARGET:g}%) | Tier-1 Target | Cache Hits % | Legacy Zero-Groq % | "
        "Avg Tokens | Token Accounting | Avg Latency (s) | Patch % | Groq % |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]

    for mode, data in results.items():
        total = data["total"]
        sources = data["sources"]
        patch_pct = round(sources.get("blueprint+patch", 0) / total * 100, 1) if total > 0 else 0.0
        groq_pct = round(sources.get("groq", 0) / total * 100, 1) if total > 0 else 0.0

        avg = data["avg_tokens"]
        if avg is None:
            lower_bound = data["known_avg_tokens"]
            avg = f">={lower_bound} (lower bound)" if lower_bound is not None else "unknown"
        lines.append(
            f"| **{mode}** | {data['evaluation_kind']} | {total} | {data['valid_rate']}% | "
            f"{'MET' if data['valid_target_met'] else 'MISSED'} | {data['tier1_rate']}% | "
            f"{'MET' if data['tier1_target_met'] else 'MISSED'} | {data['cache_hit_rate']}% | "
            f"{data['zero_groq_rate']}% | {avg} ({data['token_usage']}) | {data['token_accounting']} | "
            f"{data['avg_latency']}s | {patch_pct}% | {groq_pct}% |"
        )

    lines.extend([
        "",
        "Rates use all evaluated samples, including failures. Tier-1 counts only blueprint service; cache hits are separate.",
        "Legacy Zero-Groq counts blueprint + cache service; it is separate from the Tier-1 target.",
        "Mock token totals and averages are synthetic; they do not measure real-provider savings.",
        "Partial averages are known-token lower bounds divided by all samples; unknown usage is not measured zero.",
        "Complete accounting covers returned-response usage reports, not unreported provider costs.",
    ])
    return "\n".join(lines)


def record_benchmark_stats(
    stats_path: pathlib.Path, results: dict[str, dict[str, Any]], metadata: dict[str, Any] | None = None,
) -> None:
    """Append benchmark run summary to stats.jsonl."""
    try:
        stats_path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "timestamp": metadata["timestamp"] if metadata is not None else datetime.now(timezone.utc).isoformat(),
            "type": "benchmark_evaluation",
            "results": results,
        }
        if metadata is not None:
            record["metadata"] = metadata
        with open(stats_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.warning("Could not write benchmark record to %s: %s", stats_path, exc)


def main(*, candidates_dir: pathlib.Path | None = None) -> int:
    parser = argparse.ArgumentParser(description="AppForge Spec Engine Benchmark Evaluator")
    parser.add_argument(
        "--mode",
        choices=["all", "groq_only", "tfidf_only", "full_engine"],
        default="all",
        help="Evaluation mode (default: all)",
    )
    parser.add_argument("--sample", type=int, default=None, help="Sample size to evaluate (default: all)")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic sampling seed (default: 42)")
    parser.add_argument(
        "--test-file",
        type=pathlib.Path,
        default=_ROOT / "data" / "test.jsonl",
        help="Path to test dataset JSONL file",
    )
    parser.add_argument(
        "--stats-file",
        type=pathlib.Path,
        default=None,
        help="Path to stats JSONL file (live default: data/stats.jsonl; mock default: disposable temporary file)",
    )
    parser.add_argument(
        "--cache-dir",
        type=pathlib.Path,
        default=_ROOT / ".cache" / "eval_cache",
        help="Legacy option; cold evaluations use disposable caches and leave this path untouched",
    )
    parser.add_argument(
        "--output-json",
        type=pathlib.Path,
        default=None,
        help="Optional new JSON output path; existing files are never overwritten",
    )
    parser.add_argument("--mock", action="store_true", help="Use deterministic mock provider for offline testing")
    args = parser.parse_args()
    if args.output_json is not None and args.output_json.exists():
        parser.error("Output JSON already exists; choose a new --output-json path.")

    with mock_offline() if args.mock else nullcontext() as workspace:
        if args.stats_file is None:
            args.stats_file = workspace / "stats.jsonl" if args.mock else _ROOT / "data" / "stats.jsonl"
        return _run_evaluation(args, candidates_dir)


def _run_evaluation(args, candidates_dir: pathlib.Path | None) -> int:
    modes = ["groq_only", "tfidf_only", "full_engine"] if args.mode == "all" else [args.mode]

    dataset_bytes = args.test_file.read_bytes()
    test_cases = _sample_test_prompts(dataset_bytes, args.sample, args.seed)
    if not test_cases:
        logger.error("No test cases found in %s", args.test_file)
        return 1

    blueprints = load_blueprints() if modes != ["groq_only"] or args.mock else {}
    nlp = SpecNLP() if "full_engine" in modes else None

    providers = None
    if args.mock:
        providers = [MockEvalProvider("mock_groq", blueprints=blueprints)]

    metadata = _run_metadata(dataset_bytes, args.seed, len(test_cases), providers)
    metadata["nlp"] = {
        "classifier_loaded": bool(nlp is not None and getattr(nlp, "ready", False)),
        "ner_loaded": bool(nlp is not None and getattr(nlp, "ner_ready", False)),
        "ner_components": list(getattr(getattr(nlp, "ner", None), "pipe_names", [])),
    }
    if nlp is not None:
        logger.info("Local NLP artifacts: classifier_loaded=%s, ner_loaded=%s, components=%s",
                    metadata["nlp"]["classifier_loaded"], metadata["nlp"]["ner_loaded"],
                    metadata["nlp"]["ner_components"])
    labels = _evaluation_labels(providers)
    logger.info("Run %s: seed=%d, samples=%d", metadata["run_id"], args.seed, len(test_cases))
    logger.info("Starting %s benchmark on %d test cases across modes: %s", labels["evaluation_kind"], len(test_cases), modes)
    results = run_benchmark(
        modes=modes,
        test_cases=test_cases,
        blueprints=blueprints,
        nlp=nlp,
        providers=providers,
        cache_dir=args.cache_dir,
        stats_file=args.stats_file,
        candidates_dir=candidates_dir,
    )

    table = format_benchmark_table(results)
    print("\n" + "=" * 80)
    print(f"APPFORGE BENCHMARK EVALUATION RESULTS ({labels['evaluation_kind']}; {labels['token_usage']} tokens)")
    print("=" * 80)
    print(table)
    print("=" * 80 + "\n")

    record_benchmark_stats(args.stats_file, results, metadata)

    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        try:
            # Exclusive creation also protects a file created after the preflight check.
            with open(args.output_json, "x", encoding="utf-8") as f:
                json.dump({"metadata": metadata, **results}, f, indent=2, ensure_ascii=False)
        except FileExistsError:
            logger.error("Output JSON already exists; choose a new --output-json path.")
            return 1
        logger.info("Detailed JSON saved to %s", args.output_json)

    # Report each target independently, without changing samples or routing.
    for mode, data in results.items():
        for metric, name, target, met_key in (
            ("valid_rate", "Eventual valid-spec rate", VALID_SPEC_TARGET, "valid_target_met"),
            ("tier1_rate", "Tier-1 blueprint rate", TIER1_TARGET, "tier1_target_met"),
        ):
            met = data[met_key]
            log = logger.info if met else logger.warning
            log("[%s %s] Target %s: %s %.2f%% (target >= %g%%)",
                data["evaluation_kind"], mode, "met" if met else "missed", name, data[metric], target)

    return 0


if __name__ == "__main__":
    sys.exit(main())
