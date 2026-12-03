"""
generator/engine.py
-------------------
Spec Engine core logic:
- load_blueprints: load and validate BlueprintWrapper JSON files from blueprints/
- apply_patch: apply up to 20 Groq patch ops to an AppSpec dictionary (immutable)
- auto_repair: repair referential inconsistencies without granting new permissions
- summarize: compact human-readable text representation of a spec
- uncovered: find mentioned terms not covered by a blueprint
- TfidfFallback: TF-IDF retrieval over blueprints when classifier models are missing
"""

from __future__ import annotations

import copy
import json
import pathlib
import re
from typing import Any

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from generator.blueprint_registry import BLUEPRINT_REGISTRY, validate_blueprint_registry
from generator.spec_schema import BlueprintWrapper
from generator.make_blueprints import normalize_spec
from generator.request_text import routing_text


# ---------------------------------------------------------------------------
# 1. load_blueprints
# ---------------------------------------------------------------------------

def load_blueprints(directory: str | pathlib.Path | None = None, *, registry=None) -> dict[str, BlueprintWrapper]:
    """
    Read blueprints/*.json (skipping the candidates/ subfolder), validate each
    with BlueprintWrapper, and skip invalid files with a printed warning.
    Returns a dictionary keyed by blueprint id.
    """
    registry = BLUEPRINT_REGISTRY if registry is None else registry
    validate_blueprint_registry(registry)
    if directory is None:
        directory = pathlib.Path(__file__).resolve().parent.parent / "blueprints"
    else:
        directory = pathlib.Path(directory)

    if not directory.exists() or not directory.is_dir():
        return {}

    if directory.name == "candidates":
        return {}

    blueprints: dict[str, BlueprintWrapper] = {}

    for path in sorted(directory.iterdir()):
        if path.name == "candidates":
            continue
        if not path.is_file() or path.suffix != ".json":
            continue

        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            wrapper = BlueprintWrapper.model_validate(data)
            if wrapper.id != path.stem:
                raise ValueError("Blueprint id must match its filename.")
            if wrapper.id not in registry:
                raise ValueError("Blueprint id is not registered.")
            blueprints[wrapper.id] = wrapper
        except Exception as exc:
            print(f"Warning: Skipping invalid blueprint file {path}: {exc}")

    return blueprints


# ---------------------------------------------------------------------------
# 2. apply_patch
# ---------------------------------------------------------------------------

def apply_patch(spec_dict: dict, ops: list[dict]) -> dict:
    """
    Apply a list of patch operations to spec_dict without mutating the input.
    Accepts at most 20 operations and ignores the rest.

    Supported operations:
    - rename_app: new_name
    - add_role: role (skip if present; respect 6 role max)
    - add_entity: entity (full object; skip if exists case-insensitively)
    - remove_entity: entity (name string; drop foreign keys pointing to it)
    - add_field: entity (name), field (full object; skip if field exists)
    - remove_field: entity (name), field (field name string)
    """
    spec = copy.deepcopy(spec_dict)
    if not isinstance(ops, list):
        return spec

    ops_to_apply = ops[:20]

    for op_item in ops_to_apply:
        if not isinstance(op_item, dict):
            continue

        op_name = op_item.get("op")
        if op_name is None:
            for candidate in ("rename_app", "add_role", "add_entity", "remove_entity", "add_field", "remove_field"):
                if candidate in op_item:
                    op_name = candidate
                    break

        if op_name == "rename_app":
            new_name = op_item.get("new_name")
            if new_name is None and "rename_app" in op_item and isinstance(op_item["rename_app"], str):
                new_name = op_item["rename_app"]
            if not isinstance(new_name, str) or not new_name.strip():
                continue
            spec["app_name"] = new_name.strip()

        elif op_name == "add_role":
            role = op_item.get("role")
            if role is None and "add_role" in op_item and isinstance(op_item["add_role"], str):
                role = op_item["add_role"]
            if not isinstance(role, str) or not role.strip():
                continue
            role = role.strip()
            roles = spec.setdefault("roles", [])
            if not isinstance(roles, list):
                roles = list(roles)
                spec["roles"] = roles
            if role in roles or len(roles) >= 6:
                continue
            roles.append(role)

        elif op_name == "add_entity":
            entity = op_item.get("entity")
            if not isinstance(entity, dict):
                continue
            entity_name = entity.get("name")
            if not isinstance(entity_name, str) or not entity_name.strip():
                continue
            entity_name = entity_name.strip()
            entities = spec.setdefault("entities", [])
            if not isinstance(entities, list):
                entities = list(entities)
                spec["entities"] = entities
            if any(isinstance(e, dict) and e.get("name", "").lower() == entity_name.lower() for e in entities):
                continue
            norm_res = normalize_spec({"entities": [copy.deepcopy(entity)]})
            norm_entities = norm_res.get("entities", [])
            if norm_entities:
                norm_ent = norm_entities[0]
                if "permissions" in entity and "permissions" not in norm_ent:
                    norm_ent["permissions"] = entity["permissions"]
                entities.append(norm_ent)

        elif op_name == "remove_entity":
            target_name = op_item.get("entity")
            if not isinstance(target_name, str) or not target_name.strip():
                continue
            target_name = target_name.strip()
            entities = spec.get("entities", [])
            if not isinstance(entities, list):
                continue
            matching = [
                e for e in entities
                if isinstance(e, dict) and e.get("name", "").lower() == target_name.lower()
            ]
            if not matching:
                continue
            removed_names = {e.get("name") for e in matching if e.get("name")}
            removed_lower = {n.lower() for n in removed_names}
            spec["entities"] = [
                e for e in entities
                if not (isinstance(e, dict) and e.get("name", "").lower() in removed_lower)
            ]
            for e in spec["entities"]:
                if isinstance(e, dict) and "fields" in e and isinstance(e["fields"], list):
                    e["fields"] = [
                        f for f in e["fields"]
                        if not (
                            isinstance(f, dict)
                            and f.get("type") == "foreignkey"
                            and (
                                f.get("to") in removed_names
                                or (isinstance(f.get("to"), str) and f.get("to", "").lower() in removed_lower)
                            )
                        )
                    ]

        elif op_name == "add_field":
            entity_name = op_item.get("entity")
            field = op_item.get("field")
            if not isinstance(entity_name, str) or not isinstance(field, dict):
                continue
            field_name = field.get("name")
            if not isinstance(field_name, str) or not field_name.strip():
                continue
            field_name = field_name.strip()
            entities = spec.get("entities", [])
            if not isinstance(entities, list):
                continue
            target_ent = None
            for e in entities:
                if isinstance(e, dict) and e.get("name", "").lower() == entity_name.strip().lower():
                    target_ent = e
                    break
            if target_ent is None:
                continue
            fields = target_ent.setdefault("fields", [])
            if not isinstance(fields, list):
                fields = list(fields)
                target_ent["fields"] = fields
            if any(isinstance(f, dict) and f.get("name", "").lower() == field_name.lower() for f in fields):
                continue
            norm_res = normalize_spec({
                "entities": [{"name": target_ent.get("name", "Temp"), "fields": [copy.deepcopy(field)]}]
            })
            norm_fields = norm_res.get("entities", [{}])[0].get("fields", [])
            if norm_fields:
                fields.append(norm_fields[0])
            else:
                fields.append(field)

        elif op_name == "remove_field":
            entity_name = op_item.get("entity")
            field_name = op_item.get("field")
            if not isinstance(entity_name, str) or not isinstance(field_name, str):
                continue
            entities = spec.get("entities", [])
            if not isinstance(entities, list):
                continue
            target_ent = None
            for e in entities:
                if isinstance(e, dict) and e.get("name", "").lower() == entity_name.strip().lower():
                    target_ent = e
                    break
            if target_ent is None:
                continue
            fields = target_ent.get("fields", [])
            if not isinstance(fields, list):
                continue
            target_ent["fields"] = [
                f for f in fields
                if not (isinstance(f, dict) and f.get("name", "").lower() == field_name.strip().lower())
            ]

    return spec


# ---------------------------------------------------------------------------
# 3. auto_repair
# ---------------------------------------------------------------------------

def auto_repair(spec_dict: dict) -> dict:
    """
    Deterministically repair a spec dictionary:
    - Drop foreignkey fields whose 'to' entity does not exist.
    - Drop permission entries for roles not in roles.
    - Preserve omitted permissions as denied access and optional field settings.
    Returns a new dict (does not mutate input).
    """
    spec = copy.deepcopy(spec_dict)

    entities = spec.get("entities", [])
    if isinstance(entities, list):
        entity_names = {
            e.get("name") for e in entities
            if isinstance(e, dict) and isinstance(e.get("name"), str)
        }
        for ent in entities:
            if isinstance(ent, dict) and "fields" in ent and isinstance(ent["fields"], list):
                for f in ent["fields"]:
                    if isinstance(f, dict):
                        if "choices" in f and "options" not in f:
                            f["options"] = f.pop("choices")
                        if "target_entity" in f and "to" not in f:
                            f["to"] = f.pop("target_entity")
                ent["fields"] = [
                    f for f in ent["fields"]
                    if not (
                        isinstance(f, dict)
                        and f.get("type") == "foreignkey"
                        and f.get("to") not in entity_names
                    )
                ]

    roles = spec.get("roles", [])
    roles_set = set(roles) if isinstance(roles, list) else set()
    if isinstance(entities, list):
        for ent in entities:
            if isinstance(ent, dict) and "permissions" in ent and isinstance(ent["permissions"], dict):
                ent["permissions"] = {
                    r: p for r, p in ent["permissions"].items()
                    if r in roles_set
                }

    # Runtime repair must preserve explicit access restrictions and optional
    # fields. Blueprint authoring defaults are not safe for user specs.
    return spec


# ---------------------------------------------------------------------------
# 4. summarize
# ---------------------------------------------------------------------------

def summarize(spec_dict: dict | Any) -> str:
    """
    Compact human-readable text representation of a spec.
    One line per entity formatted as 'Name: field:type, ...'
    plus a final line 'Roles: a, b, c'. No JSON.
    """
    if hasattr(spec_dict, "model_dump"):
        spec_dict = spec_dict.model_dump()
    lines: list[str] = []
    entities = spec_dict.get("entities", [])
    if isinstance(entities, list):
        for ent in entities:
            if isinstance(ent, dict):
                ename = ent.get("name", "")
                fields = ent.get("fields", [])
                field_parts: list[str] = []
                if isinstance(fields, list):
                    for f in fields:
                        if isinstance(f, dict):
                            fname = f.get("name", "")
                            ftype = f.get("type", "")
                            field_parts.append(f"{fname}:{ftype}")
                field_str = ", ".join(field_parts)
                lines.append(f"{ename}: {field_str}")

    roles = spec_dict.get("roles", [])
    roles_str = ", ".join(roles) if isinstance(roles, list) else ""
    lines.append(f"Roles: {roles_str}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 5. uncovered
# ---------------------------------------------------------------------------

def _to_plain_words(text: str) -> list[str]:
    """Convert PascalCase, snake_case, and kebab-case into lowercase plain words."""
    if not isinstance(text, str):
        return []
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    s = s.replace("_", " ").replace("-", " ")
    return s.lower().split()


def _word_stems(w: str) -> set[str]:
    """Return base forms treating simple plurals (trailing s or es) as equal."""
    stems = {w}
    if w.endswith("ies") and len(w) > 3:
        stems.add(w[:-3] + "y")
    if w.endswith("es") and len(w) > 2:
        stems.add(w[:-2])
        stems.add(w[:-1])
    elif w.endswith("s") and not w.endswith("ss") and len(w) > 1:
        stems.add(w[:-1])
    return stems


def _words_equal(w1: str, w2: str) -> bool:
    if w1 == w2:
        return True
    return bool(_word_stems(w1) & _word_stems(w2))


def _term_matches_symbol(term_words: list[str], symbol_words: list[str]) -> bool:
    if not term_words or not symbol_words:
        return False
    if len(term_words) == len(symbol_words):
        if all(_words_equal(tw, sw) for tw, sw in zip(term_words, symbol_words)):
            return True
    if "".join(term_words) == "".join(symbol_words):
        return True
    # Sub-phrase match: e.g. 'classes' matching 'ClassSession'
    if len(term_words) < len(symbol_words):
        k = len(term_words)
        for i in range(len(symbol_words) - k + 1):
            if all(_words_equal(tw, sw) for tw, sw in zip(term_words, symbol_words[i : i + k])):
                return True
    return False


def uncovered(mentioned_terms: list[str], blueprint_spec_dict: dict | Any) -> list[str]:
    """
    Return the mentioned terms that do not match any entity name, field name
    or role of the blueprint. Compares lowercase, converts PascalCase and
    snake_case to plain words, and treats simple plurals (trailing s or es) as equal.
    """
    if hasattr(blueprint_spec_dict, "spec"):
        spec = blueprint_spec_dict.spec
        if hasattr(spec, "model_dump"):
            spec = spec.model_dump()
    elif isinstance(blueprint_spec_dict, dict) and "spec" in blueprint_spec_dict:
        spec = blueprint_spec_dict["spec"]
        if hasattr(spec, "model_dump"):
            spec = spec.model_dump()
    elif hasattr(blueprint_spec_dict, "model_dump"):
        spec = blueprint_spec_dict.model_dump()
    else:
        spec = blueprint_spec_dict if isinstance(blueprint_spec_dict, dict) else {}

    raw_symbols: list[str] = []

    entities = spec.get("entities", [])
    if isinstance(entities, list):
        for ent in entities:
            if isinstance(ent, dict):
                ename = ent.get("name")
                if ename:
                    raw_symbols.append(ename)
                fields = ent.get("fields", [])
                if isinstance(fields, list):
                    for f in fields:
                        if isinstance(f, dict):
                            fname = f.get("name")
                            if fname:
                                raw_symbols.append(fname)

    roles = spec.get("roles", [])
    if isinstance(roles, list):
        for r in roles:
            if isinstance(r, str):
                raw_symbols.append(r)

    symbol_words_list = [_to_plain_words(s) for s in raw_symbols]

    uncovered_terms: list[str] = []
    for term in mentioned_terms:
        term_words = _to_plain_words(term)
        matched = False
        for sym_words in symbol_words_list:
            if _term_matches_symbol(term_words, sym_words):
                matched = True
                break
        if not matched:
            uncovered_terms.append(term)

    return uncovered_terms


# ---------------------------------------------------------------------------
# 6. TfidfFallback
# ---------------------------------------------------------------------------

class TfidfFallback:
    """
    TF-IDF retrieval over each blueprint's aliases, entity names, and field names.
    Used when classifier models are missing.
    """

    def __init__(
        self,
        blueprints: dict[str, BlueprintWrapper] | list[BlueprintWrapper] | pathlib.Path | str | None = None,
    ) -> None:
        if blueprints is None or isinstance(blueprints, (str, pathlib.Path)):
            bp_dict = load_blueprints(blueprints)
            bp_list = list(bp_dict.values())
        elif isinstance(blueprints, dict):
            bp_list = list(blueprints.values())
        elif isinstance(blueprints, list):
            bp_list = blueprints
        else:
            bp_list = []

        self.ids: list[str] = []
        self.corpus: list[str] = []

        for bp in bp_list:
            bp_id = getattr(bp, "id", None)
            if bp_id is None and isinstance(bp, dict):
                bp_id = bp.get("id", "")
            if not bp_id:
                continue

            aliases = getattr(bp, "aliases", [])
            if isinstance(bp, dict):
                aliases = bp.get("aliases", [])

            spec = getattr(bp, "spec", None)
            if spec is None and isinstance(bp, dict):
                spec = bp.get("spec", {})

            entities = getattr(spec, "entities", [])
            if isinstance(spec, dict):
                entities = spec.get("entities", [])

            entity_names: list[str] = []
            field_names: list[str] = []
            for ent in entities:
                ename = getattr(ent, "name", None)
                if ename is None and isinstance(ent, dict):
                    ename = ent.get("name", "")
                if ename:
                    entity_names.append(ename)

                fields = getattr(ent, "fields", [])
                if isinstance(ent, dict):
                    fields = ent.get("fields", [])
                for f in fields:
                    fname = getattr(f, "name", None)
                    if fname is None and isinstance(f, dict):
                        fname = f.get("name", "")
                    if fname:
                        field_names.append(fname)

            tokens = [bp_id] + _to_plain_words(bp_id) + list(aliases) + entity_names + field_names
            doc_text = " ".join(self._expand(t) for t in tokens)
            self.ids.append(bp_id)
            self.corpus.append(doc_text)

        if self.corpus:
            self.vectorizer = TfidfVectorizer(stop_words="english")
            try:
                self.tfidf_matrix = self.vectorizer.fit_transform(self.corpus)
            except ValueError as exc:
                if "empty vocabulary" not in str(exc):
                    raise
                self.vectorizer = None
                self.tfidf_matrix = None
        else:
            self.vectorizer = None
            self.tfidf_matrix = None

    @staticmethod
    def _expand(text: str) -> str:
        if not isinstance(text, str):
            return ""
        words = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
        words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", words).replace("_", " ").replace("-", " ").split()
        exp: list[str] = []
        for w in words:
            exp.append(w)
            wl = w.lower()
            if wl.endswith("s") and not wl.endswith("ss") and len(wl) > 2:
                exp.append(w[:-1])
            elif not wl.endswith("s"):
                exp.append(w + "s")
        return " ".join(exp)

    def best(self, prompt: str) -> tuple[str, float]:
        """
        Return (blueprint_id, similarity) for the best-matching blueprint.
        """
        if not self.ids or self.vectorizer is None or self.tfidf_matrix is None:
            return ("", 0.0)
        prompt_expanded = self._expand(routing_text(prompt))
        q_vec = self.vectorizer.transform([prompt_expanded])
        sims = cosine_similarity(q_vec, self.tfidf_matrix)[0]
        if len(sims) == 0:
            return ("", 0.0)
        best_idx = int(sims.argmax())
        return (self.ids[best_idx], float(sims[best_idx]))
