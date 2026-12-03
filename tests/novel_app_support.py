"""Fixture contracts and runtime helpers for full-spec acceptance."""

import json
from pathlib import Path
import subprocess
import sys
import time

from generator import generate, llm
from generator.access_requirements import requirements_for_request
from generator.requirements import verify_requirements
from web.requirements import blocks_build
from web.spec_review import validate_reviewed_spec


TEST_DIR = Path(__file__).resolve().parent
CASES = json.loads((TEST_DIR / "novel_app_cases.json").read_text(encoding="utf-8"))
BY_ID = {case["id"]: case for case in CASES["supported"]}
PILOT_CASES = ("weather_loggers", "puppet_repairs")
THEME = "forest"


def prompt_for(case):
    entity, parent, field = case["entity"], case["parent"], case["field"]
    workflow = case["mode"] in {"workflow", "owned"}
    verbs = "create, read and edit" if workflow else "create and read"
    prompt = (
        f"Make a management app for {case['family'].replace('_', ' ')}. Call it {case['app_name']}. "
        f"Use two entities, {parent} and {entity}, and two roles, operator and supervisor. "
        f"{parent} requires name as text. "
        f"{entity} requires {field} as text. "
        f"{entity}.subject references {parent}. Make subject required. "
        f"Use exactly the listed record permissions, operator can read {parent}. Supervisor can create and read {parent}. "
        f"Operator can {verbs} {entity}. Supervisor can read and edit {entity}. "
    )
    if case["mode"] == "dates":
        prompt += (
            f" {entity} requires start_date as date. {entity} requires end_date as date."
            f" {entity}.end_date must be on or after start_date."
        )
    if workflow:
        prompt += (
            f" The {entity} workflow starts at draft. Operator submits draft records to submitted."
            f" Only supervisor can approve submitted {entity}."
            " After submission, lock record edits and deletion. Use transition names submit and approve."
        )
    if case["mode"] == "owned":
        prompt += f" Operator may read only their own {entity}. Use creator ownership with supervisor as the privileged role."
    return prompt


def reference_spec(case):
    field = case["field"]
    workflow = case["mode"] in {"workflow", "owned"}
    parent = {"name": case["parent"], "permissions": {"operator": "r", "supervisor": "cr"},
              "fields": [{"name": "name", "type": "text", "required": True}]}
    entity = {
        "name": case["entity"], "permissions": {"operator": "cru" if workflow else "cr", "supervisor": "ru"},
        "fields": [{"name": field, "type": "text", "required": True},
                   {"name": "subject", "type": "foreignkey", "to": case["parent"], "required": True}],
    }
    if case["mode"] == "dates":
        entity["fields"].extend({"name": name, "type": "date", "required": True}
                                for name in ("start_date", "end_date"))
        entity["rules"] = [{"kind": "compare", "field": "end_date", "other_field": "start_date",
                            "operator": "gte", "message": "End date must follow or match start date."}]
    if workflow:
        entity["fields"].append({"name": "status", "type": "choice", "required": True,
                                 "options": ["draft", "submitted", "approved"]})
        entity["workflow"] = {
            "field": "status", "initial": "draft", "lock_after_start": True,
            "transitions": [
                {"name": "submit", "from_states": ["draft"], "to_state": "submitted", "roles": ["operator"]},
                {"name": "approve", "from_states": ["submitted"], "to_state": "approved", "roles": ["supervisor"]},
            ],
        }
    if case["mode"] == "owned":
        entity["ownership"] = {"privileged_roles": ["supervisor"]}
    return {"app_name": case["app_name"], "theme": THEME, "roles": ["operator", "supervisor"],
            "entities": [parent, entity]}


def review(prompt, spec, access, *, selected=False):
    checked = validate_reviewed_spec(spec.model_dump(mode="json"), access)
    initial = verify_requirements(prompt, checked)
    decisions = (
        {row["id"]: choice for row in initial
         if row["status"] == "ambiguous"
         and (choice := {"approval": "allow_superusers", "own_records": "creator"}.get(row["category"]))}
        if selected else {}
    )
    rows = verify_requirements(prompt, checked, decisions)
    return initial, rows, blocks_build(rows)


def spec_issues(case, spec):
    expected = llm.AppSpec.model_validate(reference_spec(case))
    if spec.app_name != expected.app_name or spec.theme != expected.theme:
        return ["app name or theme"]
    issues = []
    if set(spec.roles) != set(expected.roles):
        issues.append("role set")
    actual = {entity.name: entity for entity in spec.entities}
    if set(actual) != {entity.name for entity in expected.entities}:
        return [*issues, "entity set"]
    for want in expected.entities:
        got = actual[want.name]
        if {role: set(value) for role, value in got.permissions.items()} != {
            role: set(value) for role, value in want.permissions.items()
        }:
            issues.append(f"{want.name} permissions")
        fields = {field.name: field for field in got.fields}
        for field in want.fields:
            if fields.get(field.name) != field:
                issues.append(f"{want.name}.{field.name}")
        if got.workflow != want.workflow:
            issues.append(f"{want.name} workflow")
        if got.ownership != want.ownership or got.account_scope is not None or got.account_binding:
            issues.append(f"{want.name} access scope")
        rules = lambda entity: [rule.model_dump(exclude={"message"}) for rule in entity.rules]
        if rules(got) != rules(want):
            issues.append(f"{want.name} validation rules")
    return issues


def full_spec(prompt, providers, directory):
    # Same full-generation helper as the evaluator's groq_only mode.
    return llm._generate_full_spec(
        prompt, THEME, providers, directory / "candidates", directory / "cache",
        directory / "stats.jsonl", "novel-evaluation", None, 0, time.time(),
        access_requirements=requirements_for_request(prompt),
    )


class FixtureProvider:
    name = "fixture"
    model = "fixture"

    def __init__(self, spec):
        self.spec = spec
        self.calls = []

    def generate(self, system, user, max_tokens, messages=None, model=None):
        self.calls.append({"mode": "full" if messages is not None else "patch"})
        self.last_tokens = None
        return json.dumps(self.spec if messages is not None else {"ops": []})


def runtime_checks(case, spec, directory):
    project = generate.generate_project(spec, directory / "app", base_dir=directory)
    entity = next(entity for entity in spec.entities if entity.name == case["entity"])
    payload = {
        "roles": ["operator", "supervisor"],
        "entity": case["entity"],
        "seed": [[case["parent"], "parent", {"name": "Sample reference"}]],
        "create": {"subject": "$parent", case["field"]: case["value"]},
        "update": [case["field"], "Updated example note"],
    }
    if case["mode"] == "dates":
        payload["create"].update(start_date="2026-07-01", end_date="2026-07-02")
        payload["invalid"] = [[{"end_date": "2026-06-30"}, entity.rules[0].message]]
    if case["mode"] in {"workflow", "owned"}:
        payload["workflow"] = ["draft", "submit", "submitted", "approve", "approved"]
    if case["mode"] == "owned":
        payload.update(owned=True, search=case["value"])
    dest = project / "core" / "tests"
    (dest / "test_novel_task.py").write_bytes((TEST_DIR / "generated_catalog_batch_checks.py").read_bytes())
    (dest / "catalog_task.json").write_text(json.dumps(payload), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "manage.py", "test", "--noinput"], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180,
    )
