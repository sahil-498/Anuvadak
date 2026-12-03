"""
generator/make_dataset.py
-------------------------
Redesigned dataset generator:
- Specs come deterministically from code variations of blueprints/<domain>.json (no LLM).
- LLM is called only once per row to write a short, realistic user prompt.
- Provider rotation across Groq keys and Gemini with rate limit and failure handling.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import random
import re
import sys
import time
import warnings
from collections import Counter
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import ValidationError

from generator.blueprint_registry import BLUEPRINT_REGISTRY, validate_blueprint_registry
from generator.domains import CLASSIFIER_DOMAINS
from generator.spec_schema import AppSpec, VALID_THEMES
from generator.make_blueprints import normalize_spec
from generator.validation import repair_blueprint, audit_blueprint

_ROOT = Path(__file__).resolve().parent.parent
_BLUEPRINTS = _ROOT / "blueprints"
_DATA = _ROOT / "data"
_DATASET_FILE = _DATA / "dataset.jsonl"

CALL_SLEEP_SECONDS = 2.5

PROMPT_STYLES = [
    "one-liner",
    "vague",
    "detailed",
    "casual with typos",
    "specific roles",
]

STYLE_WORD_LIMITS: dict[str, tuple[int, int]] = {
    "one-liner": (8, 25),
    "vague": (10, 30),
    "detailed": (40, 90),
    "detailed paragraph": (40, 90),
    "casual": (12, 50),
    "casual with typos": (12, 50),
    "specific roles": (25, 70),
    "names specific roles": (25, 70),
}



# ---------------------------------------------------------------------------
# Provider Interface and Implementations
# ---------------------------------------------------------------------------

class LLMProvider:
    name: str

    def generate(
        self,
        system: str,
        user: str,
        max_tokens: int = 300,
        messages: list[dict[str, str]] | None = None,
    ) -> str:
        raise NotImplementedError


class GroqProvider(LLMProvider):
    def __init__(self, name: str, api_key: str, model: str, client_override: Any = None):
        self.name = name
        self.model = model
        self.client = client_override if client_override is not None else self._init_client(api_key)
        self._send_reasoning_effort = True
        self.last_tokens: int | None = None

    def _init_client(self, api_key: str):
        from groq import Groq
        return Groq(api_key=api_key, max_retries=0, timeout=30.0)

    def generate(
        self,
        system: str,
        user: str,
        max_tokens: int = 300,
        messages: list[dict[str, str]] | None = None,
        model: str | None = None,
    ) -> str:
        self.last_tokens = None
        self.last_usage_complete = True
        if messages is None:
            messages = [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ]
        target_model = model or self.model
        kwargs: dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if self._send_reasoning_effort:
            kwargs["reasoning_effort"] = "low"

        try:
            resp = self.client.chat.completions.create(**kwargs)
            usage = getattr(resp, "usage", None)
            if usage is not None:
                self.last_tokens = getattr(usage, "total_tokens", None)
            return resp.choices[0].message.content
        except Exception as exc:
            exc_str = str(exc).lower()
            if self._send_reasoning_effort and (
                "reasoning_effort" in exc_str
                or "extra_forbidden" in exc_str
                or "unexpected keyword argument" in exc_str
                or "unrecognized request argument" in exc_str
                or "unsupported parameter" in exc_str
                or "unknown parameter" in exc_str
                or "invalid_request_error" in exc_str
            ):
                self._send_reasoning_effort = False
                kwargs.pop("reasoning_effort", None)
                previous_tokens = self.last_tokens
                # The compatibility retry is another request; absent usage for
                # the failed request is unknown, not measured zero.
                self.last_usage_complete = False
                resp = self.client.chat.completions.create(**kwargs)
                usage = getattr(resp, "usage", None)
                retry_tokens = getattr(usage, "total_tokens", None)
                self.last_tokens = ((previous_tokens or 0) + (retry_tokens or 0)
                                    if previous_tokens is not None or retry_tokens is not None else None)
                self.last_usage_complete = previous_tokens is not None and retry_tokens is not None
                return resp.choices[0].message.content
            raise


class GeminiProvider(LLMProvider):
    def __init__(self, name: str, api_key: str, model: str, client_override: Any = None, *, http_options=None):
        self.name = name
        self.model = model
        self.http_options = http_options
        self.client = client_override if client_override is not None else self._init_client(api_key)
        self.last_tokens: int | None = None

    def _init_client(self, api_key: str):
        from google import genai
        options = {"http_options": self.http_options} if self.http_options is not None else {}
        return genai.Client(api_key=api_key, **options)

    def generate(
        self,
        system: str,
        user: str,
        max_tokens: int = 300,
        messages: list[dict[str, str]] | None = None,
        model: str | None = None,
    ) -> str:
        self.last_tokens = None
        from google.genai import types
        config = types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=max_tokens,
        )
        if messages is not None:
            contents = []
            for m in messages:
                if m.get("role") == "system":
                    continue
                role = "user" if m.get("role") == "user" else "model"
                contents.append(types.Content(role=role, parts=[types.Part.from_text(text=m.get("content", ""))]))
        else:
            contents = user
        target_model = model or self.model
        response = self.client.models.generate_content(
            model=target_model,
            contents=contents,
            config=config,
        )
        usage_metadata = getattr(response, "usage_metadata", None)
        if usage_metadata is not None:
            self.last_tokens = getattr(usage_metadata, "total_token_count", None)
        if hasattr(response, "text"):
            return response.text
        return str(response)


def build_provider_pool(groq_model: str | None = None, gemini_model: str | None = None) -> list[LLMProvider]:
    load_dotenv()
    pool: list[LLMProvider] = []

    model_groq = groq_model or os.environ.get("GROQ_MODEL") or os.environ.get("GROQ_MODEL_SMALL") or "openai/gpt-oss-20b"
    for idx, key_name in enumerate(["GROQ_API_KEY_1", "GROQ_API_KEY_2", "GROQ_API_KEY_3"], 1):
        key = os.environ.get(key_name, "").strip()
        if key:
            pool.append(GroqProvider(name=f"groq_{idx}", api_key=key, model=model_groq))

    if not pool:
        single_groq = os.environ.get("GROQ_API_KEY", "").strip()
        if single_groq:
            pool.append(GroqProvider(name="groq", api_key=single_groq, model=model_groq))

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model_gemini = gemini_model or os.environ.get("GEMINI_MODEL") or "gemini-2.5-flash"
    if gemini_key:
        pool.append(GeminiProvider(name="gemini", api_key=gemini_key, model=model_gemini))

    return pool


# ---------------------------------------------------------------------------
# Rate Limit and Error Helpers
# ---------------------------------------------------------------------------

def is_daily_limit(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "per day" in msg or "tpd" in msg or "daily" in msg or "rpd" in msg


def is_per_minute(exc: Exception) -> bool:
    if is_daily_limit(exc):
        return False
    msg = str(exc).lower()
    return "per minute" in msg or "tpm" in msg or "rpm" in msg or "429" in msg or "rate limit" in msg or "rate_limit" in msg


def parse_retry_delay(exc: Exception) -> float:
    msg = str(exc)
    match = re.search(r"try again in (\d+\.?\d*)", msg, re.IGNORECASE)
    if match:
        return float(match.group(1))
    return 30.0


# ---------------------------------------------------------------------------
# Deterministic Spec Variation
# ---------------------------------------------------------------------------

def _pascal_to_words(name: str) -> str:
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", name)
    s = re.sub(r"([a-z\d])([A-Z])", r"\1 \2", s)
    return s.lower()


def hash_spec(spec: dict) -> str:
    canon = json.dumps(spec, sort_keys=True)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def vary_spec(
    blueprint_data: dict,
    domain: str,
    rng: random.Random,
    existing_spec_hashes: set[str],
) -> tuple[dict | None, str | None, str | None, str | None]:
    """
    Deterministically vary a blueprint spec without calling an LLM.
    Returns (varied_spec, theme, spec_hash, drop_reason).
    If drop_reason is not None, the variation was dropped.
    """
    raw_spec = blueprint_data.get("spec")
    if not isinstance(raw_spec, dict):
        return None, None, None, "validation"

    spec = copy.deepcopy(raw_spec)
    aliases = blueprint_data.get("aliases", [])

    orig_entities = spec.get("entities", [])
    if not isinstance(orig_entities, list) or len(orig_entities) < 3:
        return None, None, None, "validation"

    N = len(orig_entities)
    cap = rng.randint(3, min(5, N))
    name_to_entity = {e["name"]: e for e in orig_entities if isinstance(e, dict) and "name" in e}

    # Randomly keep 3-5 entities
    initial = rng.sample(orig_entities, min(3, N))
    kept_names = [e["name"] for e in initial]
    kept_set = set(kept_names)

    # For every foreignkey in a kept entity, keep its target too if cap allows
    i = 0
    while i < len(kept_names):
        ent = name_to_entity.get(kept_names[i])
        if ent:
            for f in ent.get("fields", []):
                if isinstance(f, dict) and f.get("type") == "foreignkey":
                    target = f.get("to")
                    if target and target in name_to_entity and target not in kept_set:
                        if len(kept_names) < cap:
                            kept_names.append(target)
                            kept_set.add(target)
        i += 1

    # Reconstruct kept entities in original spec order
    kept_entities = [
        copy.deepcopy(name_to_entity[e["name"]])
        for e in orig_entities
        if e.get("name") in kept_set
    ]

    # For foreignkeys whose targets could not be kept, drop that foreignkey field
    for ent in kept_entities:
        ent["fields"] = [
            f for f in ent.get("fields", [])
            if not isinstance(f, dict) or f.get("type") != "foreignkey" or f.get("to") in kept_set
        ]

    # Keep 2-3 roles and drop permission entries for removed roles
    orig_roles = spec.get("roles", [])
    if not isinstance(orig_roles, list) or len(orig_roles) < 1:
        return None, None, None, "validation"

    R = len(orig_roles)
    num_roles = rng.randint(min(2, R), min(3, R))
    sampled_roles = rng.sample(orig_roles, num_roles)
    kept_roles = [r for r in orig_roles if r in sampled_roles]
    spec["roles"] = kept_roles

    for ent in kept_entities:
        perms = ent.get("permissions", {})
        if not isinstance(perms, dict):
            perms = {}
        filtered_perms = {r: perm for r, perm in perms.items() if r in kept_roles}
        # Ensure at least one role has crud
        has_crud = any(set(p) == set("crud") for p in filtered_perms.values())
        if not has_crud and kept_roles:
            filtered_perms[kept_roles[0]] = "crud"
        for r, p in list(filtered_perms.items()):
            if "d" in p and "u" not in p:
                filtered_perms[r] = p + "u"
        ent["permissions"] = filtered_perms

    # Optionally drop 0-2 non-required, non-foreignkey fields per entity
    # (never leave an entity with fewer than 2 fields)
    for ent in kept_entities:
        fields = ent.get("fields", [])
        candidates = [
            idx for idx, f in enumerate(fields)
            if isinstance(f, dict) and not f.get("required") and f.get("type") != "foreignkey"
        ]
        max_can_drop = len(fields) - 2
        if max_can_drop > 0 and candidates:
            num_to_drop = rng.randint(0, min(2, len(candidates), max_can_drop))
            if num_to_drop > 0:
                to_drop = set(rng.sample(candidates, num_to_drop))
                ent["fields"] = [f for idx, f in enumerate(fields) if idx not in to_drop]

    spec["entities"] = kept_entities

    # Set theme to a random one of the 5 valid themes
    chosen_theme = rng.choice(sorted(list(VALID_THEMES)))

    # Shared fix/auto-repair functions from make_blueprints.py
    spec = normalize_spec(spec)
    wrapper = {"id": domain, "aliases": aliases, "spec": spec}
    wrapper = repair_blueprint(wrapper, aliases)
    wrapper["spec"]["theme"] = chosen_theme
    spec = wrapper["spec"]

    # Validate with AppSpec
    try:
        AppSpec.model_validate(spec)
    except ValidationError:
        return None, None, None, "validation"
    except Exception:
        return None, None, None, "validation"

    # Run audit_blueprint (relaxed to 3-5 entities, allow all themes)
    issues = audit_blueprint(wrapper, domain, max_entities=5, allow_all_themes=True)
    if issues:
        return None, None, None, "audit"

    # Hash the varied spec and skip duplicates
    spec_h = hash_spec(spec)
    if spec_h in existing_spec_hashes:
        return None, None, None, "duplicate_spec"

    return spec, chosen_theme, spec_h, None


# ---------------------------------------------------------------------------
# Prompt Cleaning and LLM Request
# ---------------------------------------------------------------------------

VALID_ENDINGS = ('.', '!', '?', '"', "'", '”', '’', ')', ']', '}')


def normalize_style(style: str | None) -> str | None:
    if not style:
        return None
    s = style.lower().strip()
    if "one-liner" in s or "oneliner" in s:
        return "one-liner"
    if "vague" in s:
        return "vague"
    if "detail" in s:
        return "detailed"
    if "casual" in s:
        return "casual with typos"
    if "role" in s:
        return "specific roles"
    return s


def is_exempt_from_truncation(style: str | None) -> bool:
    if not style:
        return False
    norm = normalize_style(style)
    return norm in ("casual with typos", "one-liner")


def strip_markdown(text: str) -> tuple[str, bool]:
    # Remove ** and __ bold markers
    text = text.replace("**", "").replace("__", "")

    # Analyze lines to determine if the output is mostly list-like
    raw_lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not raw_lines:
        return "", False

    bullet_pattern = re.compile(r"^(?:[-*•+]|\d+[.)])\s+")
    heading_pattern = re.compile(r"^#+\s*")

    list_line_count = sum(1 for line in raw_lines if bullet_pattern.match(line))
    total_lines = len(raw_lines)

    inline_list_count = len(re.findall(r"(?:^|\s)(?:[-*•+]|\d+[.)])\s+", text))

    is_mostly_list = False
    if total_lines >= 2 and (list_line_count / total_lines >= 0.5):
        is_mostly_list = True
    elif inline_list_count >= 3:
        is_mostly_list = True

    # Collapse lines into plain paragraphs
    paragraphs = []
    current_para = []
    for line in text.splitlines():
        line = heading_pattern.sub("", line.strip())
        line = bullet_pattern.sub("", line.strip())
        line = line.strip()
        if not line:
            if current_para:
                paragraphs.append(" ".join(current_para))
                current_para = []
        else:
            current_para.append(line)
    if current_para:
        paragraphs.append(" ".join(current_para))

    collapsed = "\n\n".join(paragraphs).strip()
    return collapsed, is_mostly_list


def clean_prompt(raw: str, existing_prompts: set[str], style: str | None = None) -> tuple[str | None, str | None]:
    """
    Clean and validate LLM user request.
    Returns (cleaned_prompt, drop_reason).
    """
    if not raw or not raw.strip():
        return None, "bad_prompt"

    # Strip thinking text (e.g. <think>...</think>)
    text = re.sub(r"(?s)<think>.*?</think>", "", raw).strip()
    # Strip markdown code blocks if present
    text = re.sub(r"```.*?```", "", text, flags=re.DOTALL).strip()

    # Strip markdown and reject mostly list-like outputs
    text, is_mostly_list = strip_markdown(text)
    if is_mostly_list:
        return None, "bad_prompt"

    # Strip surrounding quotes
    text = text.strip()
    if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
        text = text[1:-1].strip()

    lower = text.lower()
    if "json" in lower or "schema" in lower:
        return None, "bad_prompt"

    words = text.split()
    word_count = len(words)
    if word_count < 6:
        return None, "bad_prompt"

    style_key = normalize_style(style)
    if style_key and style_key in STYLE_WORD_LIMITS:
        min_w, max_w = STYLE_WORD_LIMITS[style_key]
        if word_count < min_w * 0.7 or word_count > max_w * 1.3:
            return None, "bad_prompt"

    # Reject truncated prompts that don't end with . ! ? or closing quote/bracket
    if not is_exempt_from_truncation(style):
        if not text.endswith(VALID_ENDINGS):
            return None, "bad_prompt"

    if text in existing_prompts:
        return None, "duplicate_prompt"

    return text, None


def request_user_prompt(
    providers: list[LLMProvider],
    domain: str,
    spec: dict,
    rng: random.Random,
    existing_prompts: set[str],
    exhausted_providers: set[str],
    active_provider_idx: list[int],
    style: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """
    Perform a single small LLM call per row to obtain a user request.
    Returns (prompt, provider_name, drop_reason).
    If all providers are exhausted, drop_reason is 'ALL_EXHAUSTED'.
    """
    if style is None:
        style = rng.choice(PROMPT_STYLES)
    entity_words = [
        _pascal_to_words(e["name"])
        for e in spec.get("entities", [])
        if isinstance(e, dict) and "name" in e
    ]
    role_words = [r.replace("_", " ") for r in spec.get("roles", [])]

    style_key = normalize_style(style) or style
    min_words, max_words = STYLE_WORD_LIMITS.get(style_key, (10, 30))

    sys_prompt = (
        "You are a non-technical user describing an application you want built. "
        "Never mention JSON, schemas, fields, or technical terms. "
        f"Write plain text only, no markdown, no lists, finish your sentences, stay under {max_words} words. "
        "Output only the prompt."
    )
    user_prompt = (
        f"Write a {style} request ({min_words}-{max_words} words) for a {domain.replace('_', ' ')} management application. "
        f"Naturally mention concepts like {', '.join(entity_words)} and roles like {', '.join(role_words)} in plain words. "
        "Do not mention JSON, schemas, fields, or technical names."
    )
    max_tokens = 400 if style_key == "detailed" else 300

    temporarily_unavailable: set[str] = set()
    while True:
        available_indices = [idx for idx, p in enumerate(providers)
                             if p.name not in exhausted_providers and p.name not in temporarily_unavailable]
        if not available_indices:
            reason = "ALL_EXHAUSTED" if all(p.name in exhausted_providers for p in providers) else "api_error"
            return None, None, reason

        if active_provider_idx[0] >= len(providers):
            active_provider_idx[0] = 0

        curr_idx = active_provider_idx[0]
        if curr_idx not in available_indices:
            next_avail = [i for i in available_indices if i >= curr_idx]
            if next_avail:
                curr_idx = next_avail[0]
            else:
                curr_idx = available_indices[0]
            active_provider_idx[0] = curr_idx

        provider = providers[curr_idx]

        try:
            raw = provider.generate(system=sys_prompt, user=user_prompt, max_tokens=max_tokens)
            time.sleep(CALL_SLEEP_SECONDS)
            prompt, drop_reason = clean_prompt(raw, existing_prompts, style=style)
            if drop_reason:
                return None, provider.name, drop_reason
            return prompt, provider.name, None

        except Exception as exc:
            if is_daily_limit(exc):
                exhausted_providers.add(provider.name)
                active_provider_idx[0] = curr_idx + 1
                continue

            elif is_per_minute(exc):
                per_minute_success = False
                for _ in range(3):
                    delay = parse_retry_delay(exc)
                    time.sleep(delay + 2.0)
                    try:
                        raw = provider.generate(system=sys_prompt, user=user_prompt, max_tokens=max_tokens)
                        time.sleep(CALL_SLEEP_SECONDS)
                        prompt, drop_reason = clean_prompt(raw, existing_prompts, style=style)
                        if drop_reason:
                            return None, provider.name, drop_reason
                        per_minute_success = True
                        return prompt, provider.name, None
                    except Exception as retry_exc:
                        exc = retry_exc
                        if is_daily_limit(exc):
                            exhausted_providers.add(provider.name)
                            break
                        if not is_per_minute(exc):
                            break
                if not per_minute_success:
                    temporarily_unavailable.add(provider.name)
                    active_provider_idx[0] = curr_idx + 1
                continue

            else:
                # Other API error: try next provider once
                next_indices = [i for i in available_indices if i > curr_idx]
                if not next_indices:
                    next_indices = [i for i in available_indices if i < curr_idx]

                if next_indices:
                    next_idx = next_indices[0]
                    next_provider = providers[next_idx]
                    try:
                        raw = next_provider.generate(system=sys_prompt, user=user_prompt, max_tokens=max_tokens)
                        time.sleep(CALL_SLEEP_SECONDS)
                        prompt, drop_reason = clean_prompt(raw, existing_prompts, style=style)
                        if drop_reason:
                            return None, next_provider.name, drop_reason
                        active_provider_idx[0] = next_idx
                        return prompt, next_provider.name, None
                    except Exception:
                        return None, None, "api_error"
                else:
                    return None, None, "api_error"


# ---------------------------------------------------------------------------
# Main CLI and Execution
# ---------------------------------------------------------------------------

def main(args=None, provider_override=None, client_override=None):
    if args is None or isinstance(args, list):
        parser = argparse.ArgumentParser(description="Generate dataset with deterministic specs and LLM prompts.")
        parser.add_argument("--per-domain", type=int, default=60, help="Target rows per domain")
        parser.add_argument("--max-rows", type=int, default=None, help="Stop after N new rows")
        parser.add_argument("--seed", type=int, default=1, help="Random seed")
        parsed_args = parser.parse_args(args)
    else:
        parsed_args = args

    per_domain = getattr(parsed_args, "per_domain", 60)
    max_rows = getattr(parsed_args, "max_rows", None)
    seed = getattr(parsed_args, "seed", 1)

    rng = random.Random(seed)
    _DATA.mkdir(parents=True, exist_ok=True)

    existing_prompts: set[str] = set()
    existing_spec_hashes: set[str] = set()
    counts_per_domain: Counter[str] = Counter()

    if _DATASET_FILE.exists():
        with open(_DATASET_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                    d = data.get("domain")
                    if d:
                        counts_per_domain[d] += 1
                    p = data.get("prompt", "").strip()
                    if p:
                        existing_prompts.add(p)
                    s = data.get("spec")
                    if s:
                        existing_spec_hashes.add(hash_spec(s))
                except Exception:
                    pass

    # Dataset rows use classifier labels, not blueprint IDs. Catalog domains
    # without a classifier label are excluded rather than silently relabeled.
    validate_blueprint_registry(BLUEPRINT_REGISTRY)
    blueprint_ids: list[str] = []
    for path in sorted(_BLUEPRINTS.glob("*.json")):
        domain = BLUEPRINT_REGISTRY.get(path.stem)
        if domain not in CLASSIFIER_DOMAINS:
            print(f"[{path.stem}] skipped: unregistered or unmodeled catalog domain")
            continue
        blueprint_ids.append(path.stem)

    if provider_override is not None:
        if isinstance(provider_override, list):
            providers = provider_override
        else:
            providers = [provider_override]
    elif client_override is not None:
        if isinstance(client_override, list):
            providers = client_override
        elif isinstance(client_override, LLMProvider):
            providers = [client_override]
        else:
            providers = [GroqProvider(name="groq_1", api_key="dummy", model="openai/gpt-oss-20b", client_override=client_override)]
    else:
        providers = build_provider_pool(groq_model=os.environ.get("GROQ_MODEL_SMALL") or "openai/gpt-oss-20b")

    if not providers:
        print("No LLM providers available. Stopping.")
        return

    rows_added = 0
    drops: Counter[str] = Counter()
    rows_per_provider: Counter[str] = Counter()
    exhausted_providers: set[str] = set()
    active_provider_idx = [0]
    all_exhausted = False
    consecutive_empty_cycles = 0

    while True:
        if max_rows is not None and rows_added >= max_rows:
            break

        needed_blueprints = [bid for bid in blueprint_ids if counts_per_domain[BLUEPRINT_REGISTRY[bid]] < per_domain]
        if not needed_blueprints:
            print("All domains reached target.")
            break

        made_progress = False
        for blueprint_id in needed_blueprints:
            domain = BLUEPRINT_REGISTRY[blueprint_id]
            if max_rows is not None and rows_added >= max_rows:
                break
            if counts_per_domain[domain] >= per_domain:
                continue

            bp_path = _BLUEPRINTS / f"{blueprint_id}.json"
            if not bp_path.exists():
                continue

            try:
                bp_data = json.loads(bp_path.read_text(encoding="utf-8"))
            except Exception:
                print(f"[{domain}] dropped: json_parse")
                drops["json_parse"] += 1
                continue

            if not isinstance(bp_data, dict) or bp_data.get("id") != blueprint_id:
                print(f"[{blueprint_id}] dropped: id_mismatch")
                drops["id_mismatch"] += 1
                continue

            # Deterministic variation
            varied_spec, theme, spec_h, drop_reason = vary_spec(
                bp_data, blueprint_id, rng, existing_spec_hashes
            )
            if drop_reason:
                print(f"[{domain}] dropped: {drop_reason}")
                drops[drop_reason] += 1
                continue

            # LLM Prompt Request
            prompt, provider_name, prompt_reason = request_user_prompt(
                providers,
                domain,
                varied_spec,
                rng,
                existing_prompts,
                exhausted_providers,
                active_provider_idx,
            )

            if prompt_reason == "ALL_EXHAUSTED":
                all_exhausted = True
                break

            if prompt_reason:
                print(f"[{domain}] dropped: {prompt_reason}")
                drops[prompt_reason] += 1
                continue

            # Append row
            row = {
                "prompt": prompt,
                "theme": theme,
                "domain": domain,
                "blueprint_id": blueprint_id,
                "spec": varied_spec,
                "provider": provider_name,
            }
            with open(_DATASET_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

            existing_prompts.add(prompt)
            existing_spec_hashes.add(spec_h)
            counts_per_domain[domain] += 1
            if provider_name:
                rows_per_provider[provider_name] += 1
            rows_added += 1
            made_progress = True
            print(f"[{domain}] Added row (total {counts_per_domain[domain]})")

        if all_exhausted:
            print("\n[ALL EXHAUSTED] All providers exhausted. Stopping cleanly.")
            break

        if made_progress:
            consecutive_empty_cycles = 0
        else:
            consecutive_empty_cycles += 1
            if consecutive_empty_cycles >= 10:
                break

    # Summary
    print("\n--- Summary ---")
    print(f"Rows added: {rows_added}")
    print("Drops by reason:")
    for r in ["validation", "audit", "json_parse", "api_error", "bad_prompt", "duplicate_spec", "duplicate_prompt"]:
        print(f"  {r}: {drops.get(r, 0)}")
    print("Rows per provider:")
    all_provider_names = sorted(set(list(rows_per_provider.keys()) + [p.name for p in providers]))
    for prov in all_provider_names:
        print(f"  {prov}: {rows_per_provider.get(prov, 0)}")


if __name__ == "__main__":
    main()
