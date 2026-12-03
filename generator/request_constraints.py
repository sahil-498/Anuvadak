"""Deterministic checks for explicit, unambiguous user requirements.

These checks supplement structural validation; they are not a complete natural
language parser. They only reject a result when a directly stated constraint
can be checked against validated names, fields or permissions.
"""
import re

from generator.engine import _to_plain_words, _term_matches_symbol
from generator.spec_schema import AppSpec
from generator.request_text import schema_instructions


def _matches(phrase: str, name: str) -> bool:
    return _term_matches_symbol(_to_plain_words(phrase), _to_plain_words(name))


def matching_entities(phrase, entities):
    """Prefer an explicit name over entities that only share part of it."""
    name = "".join(_to_plain_words(phrase))
    exact = [entity for entity in entities if "".join(_to_plain_words(entity.name)) == name]
    return exact or [entity for entity in entities if _matches(phrase, entity.name)]


def permission_targets(clause, entities):
    phrases = [re.sub(r"^(?:the|any|all)\s+", "", phrase.strip(), flags=re.I)
               for phrase in re.split(r",|\b(?:and|or)\b", clause, flags=re.I) if phrase.strip()]
    if any(phrase.lower() in {"records", "anything", "everything", "all records"} for phrase in phrases):
        return list(entities), True
    groups = [matching_entities(phrase, entities) for phrase in phrases]
    names = {entity.name for group in groups for entity in group}
    return [entity for entity in entities if entity.name in names], all(groups)


_ACTIONS = {"add": "c", "create": "c", "edit": "u", "update": "u",
            "remove": "d", "delete": "d", "read": "r", "view": "r", "access": "crud"}
_VERB = "(?:" + "|".join(_ACTIONS) + ")"
_MODAL = r"(?:can not|cannot|can't|must not|may not|can|may|allowed to)"


def permission_clauses(prompt: str):
    """Explicit modal CRUD clauses; conjunctions of verbs/targets stay in scope.

    A following modal clause starts a new scope and may inherit its subject.
    Unrecognized language remains for full generation rather than schema edits.
    """
    previous_role = None
    clauses = re.split(r"[.;]|\b(?:and|but|while)\s+(?=(?:[a-z][a-z0-9_]*\s+)?" + _MODAL + r"\b)", prompt, flags=re.I)
    pattern = (r"(?:(?P<role>[a-z][a-z0-9_]*)(?:\s+role\s+that)?\s+)?"
               r"(?P<modal>" + _MODAL + r")\s+(?P<only>only\s+)?"
               r"(?P<actions>" + _VERB + r"(?:\s*(?:,|and|or)\s*" + _VERB + r")*)\s+(?P<targets>.+)")
    for clause in clauses:
        match = re.search(pattern, clause.strip(), re.I)
        if not match:
            continue
        role = match["role"] or previous_role
        previous_role = role
        if role:
            actions = re.findall(_VERB, match["actions"], re.I)
            yield role, set("".join(_ACTIONS[a.lower()] for a in actions)), match["targets"], "not" in match["modal"].lower() or match["modal"].lower() in {"cannot", "can't"}, bool(match["only"])


def validate_request_constraints(prompt: str, spec: AppSpec) -> None:
    # Only reject directly recognized, deterministic postconditions. Ambiguous
    # requirements are reviewed separately and never silently interpreted.
    from generator.requirements import verify_requirements
    for item in verify_requirements(prompt, spec):
        if item['status'] == 'missing' and item['category'] in {'required_field', 'approval', 'nonnegative', 'relationship', 'date_order', 'workflow_effect'}:
            raise ValueError('A specific requested requirement is missing from the specification.')
    named = re.search(r"(?i:\b(?:call|name)\s+it)\s+(?:[\"']([^\"']+)[\"']|([A-Za-z][A-Za-z0-9]*(?:\s+(?!(?i:and|but|with|for|that)\b)[A-Za-z][A-Za-z0-9]*){0,4}))", prompt)
    if named:
        requested = named.group(1) or named.group(2)
        normalized = re.sub(r"[^A-Za-z0-9]", "", requested)
        if spec.app_name.casefold() != normalized.casefold():
            raise ValueError(f"Requested app_name {requested!r} was not implemented.")

    for action, kind, name, target in schema_instructions(prompt):
        entities = [entity for entity in spec.entities if _matches(target or name, entity.name)]
        if kind == "entity":
            satisfied = bool(entities) if action == "add" else not entities
        else:
            satisfied = bool(entities) and all(
                any(_matches(name, field.name) for field in entity.fields) == (action == "add")
                for entity in entities)
        if not satisfied:
            raise ValueError(f"Requested {action} {kind} {name!r} was not implemented.")

    for match in re.finditer(r"\b(?:do not include|don't include|without|exclude|omit|no)\s+([^.;]+)", prompt, re.I):
        clause = re.split(r"\b(?:but|with|instead)\b", match.group(1), maxsplit=1, flags=re.I)[0]
        for phrase in re.split(r",|\b(?:and|or)\b", clause, flags=re.I):
            phrase = re.sub(r"^(?:the|any|a|an)\s+", "", phrase.strip(), flags=re.I)
            for entity in spec.entities:
                if _matches(phrase, entity.name):
                    raise ValueError(f"Explicitly excluded entity {entity.name!r} is still present.")

    for subject, actions, clause, denied, only in permission_clauses(prompt):
        # Ownership itself is checked separately after the creator meaning is
        # clarified; this prefix must not become part of the entity name.
        clause = re.sub(r'^only\s+(?:their|his|her)\s+own\s+', '', clause, flags=re.I)
        roles = [role for role in spec.roles if _matches(subject, role)]
        generic_subject = subject.lower() in {"i", "we", "you", "people", "users", "staff"}
        if not roles and not generic_subject:
            raise ValueError(f"Requested role {subject!r} is missing.")
        targets, complete = permission_targets(clause, spec.entities)
        if not targets or not complete:
            raise ValueError("Requested permission targets could not be resolved.")
        # Generic subjects require interpretation, but referenced records still
        # must exist. Never turn a record action into a schema exclusion.
        for role in roles:
            for entity in targets:
                granted = set(entity.permissions.get(role, ""))
                violated = bool(granted & actions) if denied else not actions <= granted
                if violated:
                    raise ValueError(f"Requested permissions for {role!r} on {entity.name!r} were not implemented.")
            if only and not denied:
                for entity in spec.entities:
                    granted = set(entity.permissions.get(role, ""))
                    if granted - actions or (entity not in targets and granted):
                        raise ValueError(f"Role {role!r} received access beyond the requested restriction.")

    for match in re.finditer(r"\b(?:new|additional)\s+([a-z][a-z0-9_]*)\s+role\b", prompt, re.I):
        if not any(_matches(match.group(1), role) for role in spec.roles):
            raise ValueError(f"Requested role {match.group(1)!r} is missing.")

