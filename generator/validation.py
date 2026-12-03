"""
generator/validation.py
-----------------------
Shared audit and repair validation utilities for AppForge blueprints.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from pydantic import ValidationError

from generator.blueprint_registry import BLUEPRINT_REGISTRY, validate_blueprint_registry
from generator.spec_schema import BlueprintWrapper, VALID_THEMES

GENERIC_NAMES = {"Item", "Data", "Record", "Thing", "Node", "Object", "Entity", "Details"}


def _account_scoped_roles(entities):
    roles = set()
    for entity in entities if isinstance(entities, list) else []:
        scope = entity.get("account_scope") if isinstance(entity, dict) else None
        values = scope.get("roles") if isinstance(scope, dict) else None
        if isinstance(values, list):
            roles.update(role for role in values if isinstance(role, str))
    return roles


def repair_blueprint(wrapper: dict, domain_aliases: list[str]) -> dict:
    """Apply deterministic fixes to a blueprint wrapper dict."""
    w = copy.deepcopy(wrapper)

    aliases = w.get("aliases", [])
    seen = set()
    new_aliases = []
    for a in aliases:
        if a and a not in seen:
            new_aliases.append(a)
            seen.add(a)
    for a in domain_aliases:
        if a not in seen and len(new_aliases) < 6:
            new_aliases.append(a)
            seen.add(a)
    w["aliases"] = new_aliases

    spec = w.get("spec", {})
    if not isinstance(spec, dict):
        return w

    spec["theme"] = "midnight"

    roles = spec.get("roles", [])
    if not isinstance(roles, list):
        roles = []

    entities = spec.get("entities", [])
    scoped_roles = _account_scoped_roles(entities)
    if isinstance(entities, list):
        for ent in entities:
            if not isinstance(ent, dict):
                continue

            fields = ent.get("fields", [])
            if isinstance(fields, list):
                for f in fields:
                    if not isinstance(f, dict):
                        continue
                    ftype = f.get("type", "")
                    if ftype != "choice" and "options" in f:
                        if f["options"] is None:
                            del f["options"]
                    if ftype != "foreignkey" and "to" in f:
                        if f["to"] is None:
                            del f["to"]

                has_required = any(f.get("required") is True for f in fields if isinstance(f, dict))
                if not has_required:
                    text_fields = [f for f in fields if isinstance(f, dict) and f.get("type") in ("text", "longtext")]
                    if text_fields:
                        text_fields[0]["required"] = True
                    elif fields and isinstance(fields[0], dict):
                        fields[0]["required"] = True

            perms = ent.get("permissions", {})
            if not isinstance(perms, dict):
                perms = {}
            new_perms = {}
            if not perms:
                # completely empty
                for i, r in enumerate(roles):
                    if r in scoped_roles:
                        continue
                    new_perms[r] = "crud" if i == 0 else "cru" if i == 1 else "r"
            else:
                for i, r in enumerate(roles):
                    if r not in perms and r in scoped_roles:
                        continue
                    if r not in perms or not perms[r]:
                        new_perms[r] = "r"
                    else:
                        new_perms[r] = perms[r]

            ent["permissions"] = new_perms

    return w


def audit_blueprint(wrapper: dict, filename_stem: str, max_entities: int = 8, allow_all_themes: bool = False, *, registry=None) -> list[str]:
    issues = []
    registry = BLUEPRINT_REGISTRY if registry is None else registry
    validate_blueprint_registry(registry)

    validated = None
    try:
        validated = BlueprintWrapper.model_validate(wrapper)
    except ValidationError as e:
        issues.append(f"ValidationError: {str(e)}")

    wid = wrapper.get("id")
    if wid != filename_stem:
        issues.append(f"ID '{wid}' does not match filename '{filename_stem}'")
    if wid not in registry:
        issues.append(f"ID '{wid}' is not in the blueprint registry")

    aliases = wrapper.get("aliases", [])
    if not (3 <= len(aliases) <= 6):
        issues.append(f"aliases count out of bounds (3-6): {len(aliases)}")
    if any(not a for a in aliases):
        issues.append("aliases contains empty string")
    if len(aliases) != len(set(aliases)):
        issues.append("aliases are not unique")

    domain_words = set(filename_stem.replace("_", " ").split())
    has_domain_word = False
    for a in aliases:
        alias_words = set(a.lower().split())
        if domain_words.intersection(alias_words):
            has_domain_word = True
            break
    if not has_domain_word and domain_words:
        issues.append(f"No domain word from '{filename_stem}' found in aliases")

    spec = wrapper.get("spec", {})

    if not allow_all_themes:
        if spec.get("theme") != "midnight":
            issues.append("Theme is not midnight")
    else:
        if spec.get("theme") not in VALID_THEMES:
            issues.append(f"Invalid theme: {spec.get('theme')}")

    roles = spec.get("roles", [])
    scoped_roles = _account_scoped_roles(spec.get("entities", []))
    if not (2 <= len(roles) <= 4):
        issues.append(f"Role count out of bounds (2-4): {len(roles)}")

    entities = spec.get("entities", [])
    # A validated, self-contained workflow need not invent related entities.
    focused_workflow = bool(validated and len(validated.spec.entities) == 1 and validated.spec.entities[0].workflow)
    if not focused_workflow and not (3 <= len(entities) <= max_entities):
        issues.append(f"NEEDS_REGEN: Entity count out of bounds (3-{max_entities}): {len(entities)}")

    has_fk = False
    has_choice = False
    entity_names = {e.get("name") for e in entities if isinstance(e, dict)}
    referenced_by = {e.get("name"): set() for e in entities if isinstance(e, dict)}

    for ent in entities:
        if not isinstance(ent, dict):
            continue
        ename = ent.get("name")

        if ename in GENERIC_NAMES:
            issues.append(f"NEEDS_REGEN: Entity name '{ename}' is generic filler")

        fields = ent.get("fields", [])
        if not (len(fields) >= 2):
            issues.append(f"Entity '{ename}' has fewer than 2 fields")

        req_count = sum(1 for f in fields if isinstance(f, dict) and f.get("required") is True)
        if req_count < 1:
            issues.append(f"Entity '{ename}' has no required fields")

        seen_names = set()
        for f in fields:
            if not isinstance(f, dict):
                continue
            fname = f.get("name", "")
            ftype = f.get("type", "")

            norm_name = fname.lower().replace("_", "")
            if norm_name in seen_names:
                issues.append(f"Entity '{ename}' has duplicate or near-duplicate field name: {fname}")
            seen_names.add(norm_name)

            if fname == "id":
                issues.append(f"Entity '{ename}' has field named 'id'")
            if fname.endswith("_2") or re.search(r"_\d+$", fname):
                issues.append(f"Entity '{ename}' has numbered field name: {fname}")
            if fname.endswith("_value"):
                issues.append(f"Entity '{ename}' has field ending in '_value': {fname}")

            if ftype == "foreignkey":
                has_fk = True
                to_ent = f.get("to")
                if to_ent in entity_names:
                    referenced_by[to_ent].add(ename)
            if ftype == "choice":
                has_choice = True
                opts = f.get("options", [])
                if not (2 <= len(opts) <= 8):
                    issues.append(f"Entity '{ename}' field '{fname}' has {len(opts)} options (needs 2-8)")
                if any(not opt for opt in opts):
                    issues.append(f"Entity '{ename}' field '{fname}' has empty string option")

        perms = ent.get("permissions", {})
        has_crud = False
        for r in roles:
            if r not in perms:
                if r not in scoped_roles:
                    issues.append(f"Entity '{ename}' missing permission for role '{r}'")
            else:
                pstr = perms[r]
                if not pstr:
                    issues.append(f"Entity '{ename}' empty permission for role '{r}'")
                if set(pstr) == set("crud"):
                    has_crud = True
                if "d" in pstr and "u" not in pstr:
                    issues.append(f"Entity '{ename}' role '{r}' has 'd' but not 'u' in permissions")

        if not has_crud:
            issues.append(f"Entity '{ename}' does not have any role with 'crud' permissions")

    if not has_fk and not focused_workflow:
        issues.append("NEEDS_REGEN: No foreignkey field found in blueprint")
    if not has_choice:
        issues.append("No choice field found in blueprint")

    orphans = []
    for ent in entities:
        if not isinstance(ent, dict):
            continue
        ename = ent.get("name")
        has_outgoing_fk = any(f.get("type") == "foreignkey" for f in ent.get("fields", []) if isinstance(f, dict))
        is_referenced = len(referenced_by[ename]) > 0
        if not is_referenced and not has_outgoing_fk:
            orphans.append(ename)
    if len(orphans) > 1:
        issues.append(f"NEEDS_REGEN: More than one orphan entity found: {orphans}")

    return issues
