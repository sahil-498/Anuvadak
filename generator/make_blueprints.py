"""
generator/make_blueprints.py
----------------------------
Build blueprints/<domain>.json for every supported domain.

- library, inventory, clinic: loaded directly from examples/.
- All other domains: call Groq (JSON mode) to generate an AppSpec, validate
  it with Pydantic, retry up to 2 extra times on validation failure, then
  wrap as a BlueprintWrapper and write to blueprints/<domain>.json.

Run as:  python -m generator.make_blueprints

Environment variables (loaded from .env via python-dotenv):
  GROQ_API_KEY  - required for non-example domains
  GROQ_MODEL    - required for non-example domains
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import time
import re
import argparse

from dotenv import load_dotenv
from pydantic import ValidationError

from generator.domains import ALL_DOMAINS
from generator.blueprint_registry import BLUEPRINT_REGISTRY
from generator.spec_schema import AppSpec, BlueprintWrapper
from generator.validation import repair_blueprint, audit_blueprint

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_HERE = pathlib.Path(__file__).parent          # generator/
_ROOT = _HERE.parent                           # appforge/
_EXAMPLES = _ROOT / "examples"
_BLUEPRINTS = _ROOT / "blueprints"

# ---------------------------------------------------------------------------
# Domain list
# ---------------------------------------------------------------------------

# Domains whose blueprints come directly from examples/ (no Groq needed).
EXAMPLE_DOMAINS: dict[str, str] = {
    "library": "library.json",
    "inventory": "inventory.json",
    "clinic": "clinic.json",
}

# Seed aliases let the preparation utility create the original blueprints even
# when their files are absent. Shipped catalog wrappers are the source of truth
# for registered blueprint IDs and may include several IDs in one domain.
DOMAIN_ALIASES: dict[str, list[str]] = {
    "library":            ["library management", "book lending", "library catalog", "book tracker"],
    "library_circulation": ["library circulation", "library loan issue and return", "book lending circulation", "library stock lending"],
    "inventory":          ["inventory management", "stock tracker", "supplier product records", "product stock records"],
    "clinic":             ["clinic management", "medical records", "patient management", "doctor scheduling"],
    "school":             ["school management", "student records", "course enrollment records", "classroom records"],
    "hr":                 ["hr management", "employee records", "staff attendance", "personnel directory"],
    "leave_approvals":    ["employee leave approvals", "staff leave requests", "time off approval process"],
    "expense_claims":     ["employee expense claims", "expense reimbursement requests", "staff expense approval", "expense claims workflow"],
    "gym":                ["gym management", "fitness center", "membership tracker", "fitness class records"],
    "hotel":              ["hotel management", "room booking", "guest management", "hospitality system"],
    "restaurant":         ["restaurant management", "menu management", "table booking", "food ordering"],
    "pharmacy":           ["pharmacy management", "medicine inventory", "prescription tracker", "drug store"],
    "car_rental":         ["car rental", "vehicle hire", "fleet management", "auto rental"],
    "event_planning":     ["event planning", "event management", "venue booking", "conference organizer"],
    "hostel":             ["hostel management", "dormitory system", "hostel room booking", "budget lodging"],
    "salon":              ["salon management", "beauty appointments", "haircut booking", "spa management"],
    "warehouse":          ["warehouse management", "stock control", "logistics system", "goods storage"],
    "ngo_donations":      ["ngo donations", "donation tracker", "charity management", "fundraising system"],
    "college_admissions": ["college admissions", "student admission", "enrollment system", "application tracker"],
    "helpdesk_tickets":   ["helpdesk tickets", "support tickets", "it help desk", "customer support system"],
    "real_estate":        ["real estate", "property management", "estate agency", "property listings"],
    "vet_clinic":         ["vet clinic", "veterinary management", "pet care", "animal hospital"],
    "tuition_center":     ["tuition center", "tutoring management", "coaching institute", "private lessons"],
    "bookstore":          ["bookstore management", "book shop", "book sales", "book retail"],
    "laundry":            ["laundry management", "dry cleaning", "laundry orders", "wash and fold"],
    "parking":            ["parking management", "parking lot", "vehicle parking", "car park system"],
    "coworking_space":    ["coworking space", "shared office", "shared room booking", "flexible workspace"],
    "courier":            ["courier management", "delivery tracking", "parcel service", "logistics courier"],
    "equipment_maintenance": ["equipment maintenance", "maintenance work orders", "asset repair tracking", "equipment service management"],
}


def _load_registered_aliases() -> None:
    """Refresh alias metadata from valid shipped wrappers, without loading providers."""
    for blueprint_id in BLUEPRINT_REGISTRY:
        path = _BLUEPRINTS / f"{blueprint_id}.json"
        try:
            wrapper = BlueprintWrapper.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, ValidationError):
            # The catalog audit reports missing or invalid wrappers. Keep seed
            # aliases available for the original domains when a file is absent.
            continue
        if wrapper.id == blueprint_id:
            DOMAIN_ALIASES[blueprint_id] = wrapper.aliases


_load_registered_aliases()

# ---------------------------------------------------------------------------
# Load the library.json worked example for the prompt
# ---------------------------------------------------------------------------

def _load_library_example() -> str:
    """Return the full text of examples/library.json for use in the prompt."""
    path = _EXAMPLES / "library.json"
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return "{}"


# ---------------------------------------------------------------------------
# Groq prompt
# ---------------------------------------------------------------------------

def make_rules_block(theme: str = "midnight") -> str:
    return (
        "Return one JSON object with exactly the keys app_name, theme, roles, entities. "
        "roles is a list of lowercase snake_case strings (max 4). "
        "entities is a LIST of objects with keys name (PascalCase), fields, permissions. "
        "fields is a LIST of objects. "
        "Each field has only these keys: name (snake_case, never ending in _id), type, required, unique, "
        "plus options for choice and to for foreignkey. "
        "type must be exactly one of: text, longtext, integer, decimal, boolean, date, datetime, choice, foreignkey. "
        "Never use string, CharField, ForeignKey, IntegerField. "
        "No other keys such as max_length or null. "
        "permissions is an object mapping each role to a string of letters from c, r, u, d. "
        "Use 3 to 6 entities, at least one foreignkey and one choice field. "
        f"Theme must be {theme}."
    )

_RULES_BLOCK = make_rules_block("midnight")

_SYSTEM_PROMPT = (
    "You are an app specification generator for AppForge, a Django scaffolding tool.\n"
    "Return ONLY valid JSON - no markdown fences, no prose, no trailing text.\n\n"
    + _RULES_BLOCK
    + "\n\n"
    "Naming rules (strictly enforced - any violation causes rejection):\n"
    "- app_name: PascalCase, matches ^[A-Z][A-Za-z0-9]{0,40}$, not one of:\n"
    "  django, test, admin, auth, sessions, contenttypes, messages, staticfiles\n"
    "- roles: 2-4 items, each matches ^[a-z][a-z0-9_]{0,30}$, no double underscores\n"
    "- entities: 3-6 items, each name matches ^[A-Z][A-Za-z0-9]{0,40}$ (PascalCase)\n"
    "- field names: match ^[a-z][a-z0-9_]{0,40}$, no __, must not end with _ or _id\n"
    "- theme: midnight\n"
    "- At least ONE foreignkey field and ONE choice field across all entities\n"
    "- Every entity must have at least 2 fields, and at least 1 required field\n"
    "- Every entity must assign non-empty permissions to EVERY role\n"
    "- At least one role must have 'crud' on every entity\n"
    "- Never assign 'd' without also assigning 'u' in permissions\n"
    "- No orphan entities: every entity (except possibly one root) must have a foreignkey OR be referenced by a foreignkey\n"
    "- No duplicate or near-duplicate field names inside an entity, no fields named 'id' or ending in '_value' or '_2'\n"
    "- Choice fields must have 2 to 8 options (no empty strings)\n"
    "- Every permission role key must appear in the top-level roles list\n"
    '- Use "options" (not "choices") for choice fields\n'
    '- Use "to" (not "target_entity") for foreignkey fields\n'
    "\nWorked example (library domain):\n"
    + _load_library_example()
)

_USER_PROMPT_TEMPLATE = """\
Generate an AppSpec for a {domain} management application.
Requirements:
- 3 to 6 entities relevant to {domain}
- at least one foreignkey field and at least one choice field
- 2 to 4 roles appropriate for {domain}
- fields named in snake_case, not ending in _id or _
Return ONLY the JSON object.
"""


# ---------------------------------------------------------------------------
# Deterministic normalizer
# ---------------------------------------------------------------------------

# Maps alias type names -> canonical AppSpec type names (case-sensitive lookup first,
# then lowercase fallback).
_TYPE_ALIASES: dict[str, str] = {
    # text
    "string":        "text",
    "char":          "text",
    "charfield":     "text",
    "CharField":     "text",
    "varchar":       "text",
    # longtext
    "textfield":     "longtext",
    "TextField":     "longtext",
    # integer
    "integerfield":  "integer",
    "IntegerField":  "integer",
    "int":           "integer",
    # decimal
    "decimalfield":  "decimal",
    "DecimalField":  "decimal",
    "float":         "decimal",
    # boolean
    "booleanfield":  "boolean",
    "BooleanField":  "boolean",
    "bool":          "boolean",
    # date
    "datefield":     "date",
    "DateField":     "date",
    # datetime
    "datetimefield": "datetime",
    "DateTimeField": "datetime",
    # foreignkey
    "ForeignKey":    "foreignkey",
}

# Keys allowed on a field object; everything else is dropped.
_ALLOWED_FIELD_KEYS = {"name", "type", "required", "unique", "options", "to"}


def normalize_spec(data: dict) -> dict:
    """
    Deterministic normalizer applied before Pydantic validation.

    Fixes common gpt-oss model mistakes:
    1. Type aliases: maps variant spellings to canonical AppSpec types.
    2. entities as a dict -> convert to list of objects.
    3. fields as a dict -> convert to list of objects.
    4. Drop unknown field-level keys (e.g. max_length, null, description).

    Returns a new dict; never mutates the input.
    """
    result = dict(data)

    # --- entities dict -> list ---
    entities_raw = result.get("entities", [])
    if isinstance(entities_raw, dict):
        converted: list[dict] = []
        for ename, ebody in entities_raw.items():
            if isinstance(ebody, dict):
                entry = dict(ebody)
                if "name" not in entry:
                    entry["name"] = ename
            else:
                entry = {"name": ename}
            converted.append(entry)
        entities_raw = converted

    if not isinstance(entities_raw, list):
        entities_raw = []

    normalized_entities: list[dict] = []
    for entity in entities_raw:
        if not isinstance(entity, dict):
            continue
        entity = dict(entity)

        # --- fields dict -> list ---
        fields_raw = entity.get("fields", [])
        if isinstance(fields_raw, dict):
            converted_fields: list[dict] = []
            for fname, fbody in fields_raw.items():
                if isinstance(fbody, dict):
                    fentry = dict(fbody)
                    if "name" not in fentry:
                        fentry["name"] = fname
                else:
                    fentry = {"name": fname, "type": str(fbody)}
                converted_fields.append(fentry)
            fields_raw = converted_fields

        if not isinstance(fields_raw, list):
            fields_raw = []

        normalized_fields: list[dict] = []
        for field in fields_raw:
            if not isinstance(field, dict):
                continue
            field = dict(field)

            # Normalize type alias (exact match first, then lowercase fallback)
            raw_type = field.get("type", "")
            if isinstance(raw_type, str):
                canonical = _TYPE_ALIASES.get(raw_type) or _TYPE_ALIASES.get(raw_type.lower())
                if canonical is not None:
                    field["type"] = canonical

            # Drop unknown keys
            field = {k: v for k, v in field.items() if k in _ALLOWED_FIELD_KEYS}

            normalized_fields.append(field)

        entity["fields"] = normalized_fields
        normalized_entities.append(entity)

    result["entities"] = normalized_entities
    return result


# ---------------------------------------------------------------------------
# Groq helpers
# ---------------------------------------------------------------------------

def _get_groq_client():
    """Import and return a Groq client using env vars. Never hard-codes the key."""
    load_dotenv()
    api_key = os.environ.get("GROQ_API_KEY", "")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not set in the environment.")
    from groq import Groq  # type: ignore
    return Groq(api_key=api_key)


def _groq_model() -> str:
    load_dotenv()
    model = os.environ.get("GROQ_MODEL", "").strip()
    if not model:
        model = os.environ.get("GROQ_MODEL_SMALL", "").strip()
    if not model:
        model = "openai/gpt-oss-20b"
    return model


class RateLimitError(Exception):
    """Raised when Groq returns HTTP 429."""


def _execute_groq_call(client, model: str, messages: list[dict], domain: str) -> str:
    """Execute Groq API call with built-in rate-limit retries."""
    for attempt in range(5):
        try:
            response = client.chat.completions.create(
                model=model,
                response_format={"type": "json_object"},
                max_tokens=4000,
                messages=messages,
            )
            return response.choices[0].message.content
        except Exception as exc:
            exc_str = str(exc)
            if "429" in exc_str or "rate_limit" in exc_str.lower() or "rate limit" in exc_str.lower():
                match = re.search(r"Please try again in (\d+\.?\d*)s", exc_str)
                delay = float(match.group(1)) + 1.0 if match else 10.0
                print(f"  [RATE LIMIT] Waiting {delay:.2f}s before retry (attempt {attempt+1}/5)...")
                time.sleep(delay)
                continue
            raise
    raise RateLimitError(f"Rate limit hit for domain '{domain}' after 5 retries.")


def _call_groq(client, model: str, domain: str) -> str:
    """
    Call Groq in JSON mode and return the raw response text.
    Raises RateLimitError on HTTP 429.
    """
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user",   "content": _USER_PROMPT_TEMPLATE.format(domain=domain)},
    ]
    return _execute_groq_call(client, model, messages, domain)


def _call_groq_with_retry(client, model: str, domain: str, errors: list[str]) -> str:
    """
    Retry call feeding back a short summary (first 5 errors) of prior validation errors.
    Used on attempts 2 and 3.
    """
    # Cap feedback to at most 5 errors to keep the prompt compact.
    capped = errors[:5]
    feedback = "\n".join(capped)
    retry_prompt = (
        f"{_USER_PROMPT_TEMPLATE.format(domain=domain)}\n\n"
        f"The previous attempt failed validation with these errors:\n{feedback}\n"
        "Fix ALL of the errors listed above and return a corrected JSON object."
    )
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user",   "content": retry_prompt},
    ]
    return _execute_groq_call(client, model, messages, domain)


# ---------------------------------------------------------------------------
# Blueprint building helpers
# ---------------------------------------------------------------------------

def _parse_and_validate_spec(raw: str, domain: str = "") -> tuple[AppSpec | None, list[str]]:
    """
    Try to JSON-parse, normalize, and then Pydantic-validate raw text.
    Also applies extra custom business rules.
    Returns (AppSpec, []) on success or (None, [error_strings]) on failure.
    """
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, [f"JSON parse error: {exc}"]
    # Apply deterministic normalizer before Pydantic validation.
    data = normalize_spec(data)
    try:
        spec = AppSpec.model_validate(data)
    except ValidationError as exc:
        errors = [str(e) for e in exc.errors()]
        return None, errors

    # Custom business rules
    errors = []
    
    num_entities = len(spec.entities)
    if not (3 <= num_entities <= 8):
        errors.append(f"Entity count out of bounds (3-8): {num_entities}")
        
    num_roles = len(spec.roles)
    if not (2 <= num_roles <= 4):
        errors.append(f"Role count out of bounds (2-4): {num_roles}")

    has_fk = False
    has_choice = False
    entity_names = {e.name for e in spec.entities}
    referenced_by = {e.name: set() for e in spec.entities}

    for entity in spec.entities:
        for field in entity.fields:
            if field.type == "foreignkey":
                has_fk = True
                if field.to in entity_names:
                    referenced_by[field.to].add(entity.name)
            if field.type == "choice":
                has_choice = True
                
    if not has_fk:
        errors.append("No foreignkey field found in blueprint")
    if not has_choice:
        errors.append("No choice field found in blueprint")
        
    orphans = []
    for entity in spec.entities:
        has_crud = False
        for role in spec.roles:
            if role not in entity.permissions:
                errors.append(f"Entity {entity.name} missing permission for role {role}")
            else:
                perm = entity.permissions[role]
                if not perm:
                    errors.append(f"Entity {entity.name} has empty permission for role {role}")
                if set(perm) == set("crud"):
                    has_crud = True
                if "d" in perm and "u" not in perm:
                    errors.append(f"Entity {entity.name} role {role} has 'd' but not 'u' in permissions: {perm}")
        
        if not has_crud:
            errors.append(f"Entity {entity.name} does not have any role with 'crud' permissions")

        req_count = sum(1 for f in entity.fields if f.required)
        if req_count < 1:
            errors.append(f"Entity {entity.name} has no required fields")
            
        if len(entity.fields) < 2:
            errors.append(f"Entity {entity.name} has fewer than 2 fields")
            
        has_outgoing_fk = any(f.type == "foreignkey" for f in entity.fields)
        is_referenced = len(referenced_by[entity.name]) > 0
        if not is_referenced and not has_outgoing_fk:
            orphans.append(entity.name)
            
        seen_names = set()
        for field in entity.fields:
            fname = field.name
            if fname in seen_names:
                errors.append(f"Entity {entity.name} has duplicate field name: {fname}")
            seen_names.add(fname)
            
            if fname == "id":
                errors.append(f"Entity {entity.name} has field named 'id'")
            if fname.endswith("_2") or any(fname.endswith(f"_{i}") for i in range(10)):
                errors.append(f"Entity {entity.name} has numbered field name: {fname}")
            if fname.endswith("_value"):
                errors.append(f"Entity {entity.name} has field ending in '_value': {fname}")
                
            if field.type == "choice":
                opts = field.options or []
                if not (2 <= len(opts) <= 8):
                    errors.append(f"Entity {entity.name} field {fname} has {len(opts)} options (needs 2-8)")
                for opt in opts:
                    if not opt:
                        errors.append(f"Entity {entity.name} field {fname} has empty string option")

    if len(orphans) > 1:
        errors.append(f"More than one orphan entity found: {orphans}")

    if errors:
        return None, errors

    return spec, []


def _build_from_example(domain: str) -> BlueprintWrapper:
    """Load spec from examples/<filename> and wrap it as a BlueprintWrapper."""
    filename = EXAMPLE_DOMAINS[domain]
    path = _EXAMPLES / filename
    data = json.loads(path.read_text(encoding="utf-8"))
    spec = AppSpec.model_validate(data)
    aliases = DOMAIN_ALIASES[domain]
    return BlueprintWrapper(id=domain, aliases=aliases, spec=spec)


def _build_from_groq(domain: str, client, model: str) -> BlueprintWrapper | None:
    """
    Call Groq (up to 3 total attempts) to generate a valid spec for *domain*.
    Returns a BlueprintWrapper on success, or None if all attempts fail.
    Raises RateLimitError on HTTP 429.
    """
    errors: list[str] = []
    max_attempts = 3

    for attempt in range(1, max_attempts + 1):
        if attempt == 1:
            raw = _call_groq(client, model, domain)
        else:
            raw = _call_groq_with_retry(client, model, domain, errors)

        spec, new_errors = _parse_and_validate_spec(raw, domain)
        if spec is not None:
            aliases = DOMAIN_ALIASES[domain]
            wrapper_obj = BlueprintWrapper(id=domain, aliases=aliases, spec=spec)
            wrapper_dict = wrapper_obj.model_dump()
            
            wrapper_dict = repair_blueprint(wrapper_dict, aliases)
            audit_issues = audit_blueprint(wrapper_dict, domain)
            
            needs_regen = [iss for iss in audit_issues if "NEEDS_REGEN" in iss]
            if needs_regen:
                new_errors = needs_regen
            else:
                return BlueprintWrapper.model_validate(wrapper_dict)

        errors = new_errors
        print(
            f"  [attempt {attempt}/{max_attempts}] Validation failed for '{domain}':\n"
            + "\n".join(f"    - {e}" for e in errors)
        )

    print(f"  Skipping '{domain}' after {max_attempts} failed attempts.")
    return None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(
    domains: list[str] | None = None,
    blueprints_dir: pathlib.Path | None = None,
    groq_client=None,
    is_backfill: bool = False,
) -> dict[str, list[str]]:
    """
    Build blueprints for every domain.

    Parameters
    ----------
    domains : list of domain strings to process (defaults to registered blueprint IDs)
    blueprints_dir : output directory (defaults to blueprints/ under project root)
    groq_client : injectable Groq-compatible client (for testing without network)

    Returns
    -------
    dict with keys "created", "skipped", "failed" mapping to lists of domain names.
    """
    load_dotenv()

    if domains is None:
        domains = list(BLUEPRINT_REGISTRY)
    if blueprints_dir is None:
        blueprints_dir = _BLUEPRINTS

    blueprints_dir.mkdir(parents=True, exist_ok=True)

    # Lazy-load Groq client and model only if needed.
    _client = groq_client  # may be None; loaded on first non-example domain
    _model: str | None = None

    created: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []

    for domain in domains:
        out_path = blueprints_dir / f"{domain}.json"

        # Skip existing files unless backfilling
        if out_path.exists():
            if is_backfill:
                print(f"[backfill] {domain}")
                try:
                    with open(out_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    data = repair_blueprint(data, DOMAIN_ALIASES.get(domain, []))
                    out_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
                    # Audit it
                    issues = audit_blueprint(data, domain)
                    if any("NEEDS_REGEN" in iss for iss in issues):
                        print(f"  -> NEEDS_REGEN")
                    else:
                        print(f"  -> backfilled: {out_path}")
                    skipped.append(domain)
                except Exception as e:
                    print(f"  [ERROR] backfilling {domain}: {e}")
                    skipped.append(domain)
            else:
                print(f"[skip]    {domain} (file already exists)")
                skipped.append(domain)
            continue

        print(f"[build]   {domain}")

        try:
            if domain in EXAMPLE_DOMAINS:
                wrapper = _build_from_example(domain)
            else:
                # Lazy-init the Groq client.
                if _client is None:
                    _client = _get_groq_client()
                if _model is None:
                    _model = _groq_model()

                wrapper = _build_from_groq(domain, _client, _model)
                if wrapper is None:
                    failed.append(domain)
                    continue

                # Sleep between Groq calls to respect rate limits.
                sleep_sec = float(os.environ.get("GROQ_SLEEP_SECONDS", "3.0"))
                time.sleep(sleep_sec)

            # Final validation of the full wrapper and dropping nulls.
            wrapper_dict = wrapper.model_dump(exclude_none=True)
            if domain in EXAMPLE_DOMAINS:
                wrapper_dict = repair_blueprint(wrapper_dict, DOMAIN_ALIASES[domain])
                
            out_path.write_text(
                json.dumps(wrapper_dict, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            print(f"  -> written: {out_path}")
            created.append(domain)

        except RateLimitError as exc:
            print(f"\n[RATE LIMIT] {exc}")
            print("Stopping early to avoid further 429 errors.")
            failed.append(domain)
            break

        except Exception as exc:
            print(f"  [ERROR] {domain}: {exc}")
            failed.append(domain)

    # Summary
    print("\n--- Summary ---")
    print(f"  Created : {len(created):3d}  {created}")
    print(f"  Skipped : {len(skipped):3d}  {skipped}")
    print(f"  Failed  : {len(failed):3d}  {failed}")

    return {"created": created, "skipped": skipped, "failed": failed}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--backfill", action="store_true", help="Skip existing files")
    args = parser.parse_args()
    main(is_backfill=args.backfill)
