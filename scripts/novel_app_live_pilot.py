"""Manual live pilot. Reserve one HTTP request per provider and benchmark case."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import tempfile

import httpx
from dotenv import load_dotenv

from generator.llm import SpecError
from generator.make_dataset import GeminiProvider, GroqProvider
from scripts.generated_project_test_support import isolated_generated_project_environment
from tests.novel_app_support import BY_ID, PILOT_CASES, full_spec, prompt_for, review, runtime_checks, spec_issues


ROOT = Path(__file__).resolve().parent.parent
LEDGER = ROOT / "reports" / "novel_app_benchmark" / "physical-requests"


class RequestSlot:
    """Persistent exclusive slot. Retries and reruns cannot send a second request."""

    def __init__(self, provider, case_id, model):
        if provider not in {"groq", "gemini"} or case_id not in PILOT_CASES:
            raise ValueError("Unknown pilot slot")
        self.path = LEDGER / f"{provider}-{case_id}.json"
        self.entry = {"provider": provider, "case": case_id, "model": model}

    def reserve(self, _request):
        try:
            with self.path.open("x", encoding="utf-8") as stream:
                json.dump(self.entry, stream, indent=2)
        except FileExistsError:
            raise RuntimeError("Pilot HTTP request slot already used") from None

    def record_response(self, response):
        self.entry["http_status"] = response.status_code
        self.path.write_text(json.dumps(self.entry, indent=2) + "\n", encoding="utf-8")


def configured_providers():
    for env_name in ("GROQ_API_KEY_1", "GROQ_API_KEY_2", "GROQ_API_KEY_3", "GROQ_API_KEY"):
        key = os.environ.get(env_name, "").strip()
        if key:
            yield "groq", key, os.environ.get("GROQ_MODEL") or "openai/gpt-oss-20b"
            break
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        yield "gemini", key, os.environ.get("GEMINI_MODEL") or "gemini-2.5-flash"


def provider_for(name, key, model, transport, stack):
    if name == "groq":
        from groq import Groq
        client = stack.enter_context(Groq(api_key=key, max_retries=0, http_client=transport))
        return GroqProvider(name, api_key=key, model=model, client_override=client)
    from google import genai
    from google.genai import types
    client = stack.enter_context(genai.Client(
        api_key=key, http_options=types.HttpOptions(
            httpx_client=transport, retry_options=types.HttpRetryOptions(attempts=1), timeout=30000,
        ),
    ))
    return GeminiProvider(name, api_key=key, model=model, client_override=client)


def evaluate_once(name, key, model, case_id, output):
    case = BY_ID[case_id]
    prompt = prompt_for(case)
    slot = RequestSlot(name, case_id, model)
    result = {"provider": name, "model": model, "case": case_id}
    if slot.path.exists():
        return {**result, "outcome": "slot previously used"}
    with ExitStack() as stack:
        transport = stack.enter_context(httpx.Client(
            timeout=30.0, follow_redirects=False,
            event_hooks={"request": [slot.reserve], "response": [slot.record_response]},
        ))
        provider = provider_for(name, key, model, transport, stack)
        generated = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="appforge-novel-live-")))
        try:
            spec, info = full_spec(prompt, [provider], generated)
        except SpecError as exc:
            return {**result, "outcome": "preparation failed", "category": type(exc).__name__,
                    "http_status": slot.entry.get("http_status"), "runtime": "unverified"}
        (output / f"{name}-{case_id}-spec.json").write_text(spec.model_dump_json(indent=2), encoding="utf-8")
        _, rows, blocked = review(prompt, spec, info["access_requirements"], selected=True)
        issues = spec_issues(case, spec)
        if blocked or issues:
            return {**result, "outcome": "spec gaps", "issues": issues, "http_status": slot.entry.get("http_status"),
                    "review_blockers": [row["category"] for row in rows if row["status"] in {"missing", "ambiguous", "unsupported"}],
                    "runtime": "unverified"}
        with isolated_generated_project_environment():
            app_check = runtime_checks(case, spec, generated)
        log_name = f"{name}-{case_id}-runtime.log"
        (output / log_name).write_text(app_check.stdout + app_check.stderr, encoding="utf-8")
        return {**result, "outcome": "checked", "runtime_exit": app_check.returncode, "runtime_log": log_name}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    LEDGER.mkdir(parents=True, exist_ok=True)
    load_dotenv(ROOT / ".env")
    results = []
    available = set()
    for name, key, model in configured_providers():
        available.add(name)
        for case_id in PILOT_CASES:
            try:
                result = evaluate_once(name, key, model, case_id, args.output)
            except Exception as exc:
                # Provider exceptions can include private HTTP metadata.
                result = {"provider": name, "case": case_id, "outcome": "pilot error",
                          "category": type(exc).__name__, "runtime": "unverified"}
            results.append(result)
            print(json.dumps(result), flush=True)
    summary = {
        "results": results, "unconfigured": sorted({"groq", "gemini"} - available),
        "physical_requests": {name: len(list(LEDGER.glob(name + "-*.json"))) for name in ("groq", "gemini")},
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary["physical_requests"]))


if __name__ == "__main__":
    main()
