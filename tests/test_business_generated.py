"""Exercise an actual generated application against a disposable SQLite DB."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from generator import generate
from generator.spec_schema import AppSpec

ROOT = Path(__file__).resolve().parent.parent


def test_generated_query_measurements(tmp_path):
    spec = AppSpec.model_validate(json.loads((ROOT / 'examples/sales_inventory.json').read_text(encoding='utf-8')))
    project = generate.generate_project(spec, tmp_path / 'query', base_dir=tmp_path)
    (project / 'core/tests/test_query_measurements.py').write_text(
        (ROOT / 'tests/generated_query_checks.py').read_text(encoding='utf-8'), encoding='utf-8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', 'core.tests.test_query_measurements', '--noinput'],
                            cwd=project, env=generate._generated_project_env(), text=True, capture_output=True, timeout=90)
    print(result.stdout)
    assert result.returncode == 0, result.stdout + result.stderr


def test_generated_batched_queries_preserve_owner_scope(tmp_path):
    data = json.loads((ROOT / 'examples/sales_inventory.json').read_text(encoding='utf-8'))
    for entity in data['entities']:
        entity['ownership'] = {'privileged_roles': []}
    project = generate.generate_project(AppSpec.model_validate(data), tmp_path / 'scope', base_dir=tmp_path)
    (project / 'core/tests/test_query_scope.py').write_text(
        (ROOT / 'tests/generated_query_scope_checks.py').read_text(encoding='utf-8'), encoding='utf-8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', 'core.tests.test_query_scope', '--noinput'],
                            cwd=project, env=generate._generated_project_env(), text=True, capture_output=True, timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize('example,prompt,checks', [
    ('leave_approvals', 'Only managers may approve submitted LeaveRequests. Employees may read only their own LeaveRequests. LeaveRequest.end_date must be on or after start_date.', 'generated_leave_checks.py'),
    ('library_circulation', 'Book.available cannot become negative.', 'generated_library_checks.py'),
])
def test_fake_provider_requirements_through_generated_runtime(tmp_path, example, prompt, checks):
    from generator.llm import generate_spec
    from generator.requirements import verify_requirements
    from generator.make_dataset import LLMProvider

    data = json.loads((ROOT / 'examples' / f'{example}.json').read_text(encoding='utf-8'))
    class Fake(LLMProvider):
        name = 'fake'
        last_tokens = None
        model = ''
        def generate(self, **kwargs):
            return json.dumps(data)
    class NoNLP:
        ready = False
    spec, _ = generate_spec(prompt, data['theme'], nlp=NoNLP(), providers=[Fake()], blueprints={},
                            cache_dir=tmp_path / 'cache', stats_file=tmp_path / 'stats',
                            candidates_dir=tmp_path / 'candidates')
    rows = verify_requirements(prompt, spec)
    decisions = {row['id']: 'creator' for row in rows if row['category'] == 'own_records'}
    decisions.update({row['id']: 'allow_superusers' for row in rows if row['category'] == 'approval'})
    rows = verify_requirements(prompt, spec, decisions)
    assert all(row['status'] == 'represented' for row in rows if row['category'] != 'unverified')
    project = generate.generate_project(spec, tmp_path / 'project', base_dir=tmp_path)
    (project / 'core/tests/test_semantic_pipeline.py').write_text(
        (ROOT / 'tests' / checks).read_text(encoding='utf-8'), encoding='utf-8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', 'core.tests.test_semantic_pipeline', '--noinput'],
                            cwd=project, env=generate._generated_project_env(), text=True, capture_output=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr


def test_generated_database_constraints_and_nulls(tmp_path):
    spec = AppSpec.model_validate({"app_name": "Bounds", "theme": "ocean", "roles": ["user"],
        "entities": [{"name": "Entry", "fields": [
            {"name": "low", "type": "integer"}, {"name": "high", "type": "integer"},
            {"name": "amount", "type": "decimal"}, {"name": "code", "type": "text", "unique": True}],
            "permissions": {"user": "crud"}, "rules": [
                {"kind": "range", "field": "amount", "min": 1.5, "max": 5.5, "message": "amount out of range"},
                {"kind": "compare", "field": "low", "operator": "lte", "other_field": "high", "message": "invalid order"}]}]})
    project = generate.generate_project(spec, tmp_path / "bounds", base_dir=tmp_path)
    check = '''from decimal import Decimal
from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError
from core.models import Entry
Entry.objects.create(low=None, high=1, amount=None, code=None)
Entry.objects.create(low=1, high=None, amount=Decimal("1.5"), code=None)
for values in ({"low": 3, "high": 2}, {"amount": Decimal("1.4")}, {"amount": Decimal("5.6")}):
    try:
        with transaction.atomic(): Entry.objects.create(**values)
    except IntegrityError: pass
    else: raise AssertionError("constraint was bypassed")
Entry.objects.create(code="once")
try:
    with transaction.atomic(): Entry.objects.create(code="once")
except IntegrityError: pass
else: raise AssertionError("uniqueness was bypassed")
try: Entry(amount=Decimal("0")).full_clean()
except ValidationError as exc: assert "amount out of range" in str(exc)
else: raise AssertionError("validation message missing")
'''
    for command in (["migrate", "--noinput"], ["shell", "-c", check]):
        result = subprocess.run([sys.executable, "manage.py", *command], cwd=project,
                                env=generate._generated_project_env(), text=True, capture_output=True, timeout=90)
        assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("name", ["leave_approvals", "library_circulation", "sales_inventory"])
def test_worked_projects_check_migrate_and_run_their_suites(tmp_path, name):
    spec = AppSpec.model_validate(json.loads((ROOT / "examples" / f"{name}.json").read_text(encoding="utf-8")))
    project = generate.generate_project(spec, tmp_path / name, base_dir=tmp_path)
    for command in (["check"], ["migrate", "--noinput"], ["test", "core", "--noinput"]):
        result = subprocess.run([sys.executable, "manage.py", *command], cwd=project,
                                env=generate._generated_project_env(), text=True, capture_output=True)
        assert result.returncode == 0, f"{command}:\n{result.stdout}\n{result.stderr}"
        if command[0] == "test":
            match = re.search(r"Ran (\d+) tests?", result.stderr)
            assert match, result.stderr
            print(f"{name}: {match.group(1)} generated Django tests passed")


def test_leave_approvals_generated_http_and_separate_connections(tmp_path):
    spec = AppSpec.model_validate(json.loads((ROOT / "examples/leave_approvals.json").read_text(encoding="utf-8")))
    project = generate.generate_project(spec, tmp_path / "leave", base_dir=tmp_path)
    (project / "core/tests/test_business_runtime.py").write_text(
        (ROOT / "tests/generated_leave_checks.py").read_text(encoding="utf-8"), encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_business_runtime", "--noinput", "-v", "2"],
                            cwd=project, env=generate._generated_project_env(), text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_generated_ownership_and_foreign_keys(tmp_path):
    raw = json.loads((ROOT / "examples/leave_approvals.json").read_text(encoding="utf-8"))
    raw["entities"][0]["fields"].append({"name": "days", "type": "decimal"})
    raw["entities"][0]["fields"].append({"name": "report_group", "type": "text"})
    raw["reports"].extend([
        {"name": "monthly_days", "entity": "LeaveRequest", "operation": "sum", "field": "days",
         "group_by": "start_date", "group_interval": "month", "roles": ["employee", "manager"]},
        {"name": "average_days", "entity": "LeaveRequest", "operation": "average", "field": "days",
         "roles": ["employee", "manager"]},
    ])
    raw["entities"].append({"name": "Note", "fields": [
        {"name": "title", "type": "text", "required": True},
        {"name": "leave", "type": "foreignkey", "to": "LeaveRequest", "required": True}],
        "permissions": {"employee": "crud", "manager": "crud"}})
    project = generate.generate_project(AppSpec.model_validate(raw), tmp_path / "ownership", base_dir=tmp_path)
    (project / "core/tests/test_ownership_runtime.py").write_text(
        (ROOT / "tests/generated_ownership_checks.py").read_text(encoding="utf-8"), encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_ownership_runtime", "--noinput", "-v", "2"],
                            cwd=project, env=generate._generated_project_env(), text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_library_circulation_effects_and_concurrent_stock(tmp_path):
    raw = json.loads((ROOT / "examples/library_circulation.json").read_text(encoding="utf-8"))
    raw["roles"].append("assistant")
    for entity in raw["entities"]:
        entity["permissions"]["assistant"] = "r" if entity["name"] == "CirculationEvent" else "ru"
        if entity["name"] == "Loan":
            entity["workflow"]["transitions"][0]["roles"].append("assistant")
    project = generate.generate_project(AppSpec.model_validate(raw), tmp_path / "circulation", base_dir=tmp_path)
    (project / "core/tests/test_circulation_runtime.py").write_text(
        (ROOT / "tests/generated_library_checks.py").read_text(encoding="utf-8"), encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_circulation_runtime", "--noinput", "-v", "2"],
                            cwd=project, env=generate._generated_project_env(), text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_sales_inventory_collection_actions_and_reports(tmp_path):
    spec = AppSpec.model_validate(json.loads((ROOT / "examples/sales_inventory.json").read_text(encoding="utf-8")))
    project = generate.generate_project(spec, tmp_path / "sales", base_dir=tmp_path)
    (project / "core/tests/test_sales_runtime.py").write_text(
        (ROOT / "tests/generated_sales_checks.py").read_text(encoding="utf-8"), encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_sales_runtime", "--noinput", "-v", "2"],
                            cwd=project, env=generate._generated_project_env(), text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
