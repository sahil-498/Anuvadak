"""Catalog workflow checks against shipped routing and disposable generated apps."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from generator import generate
from generator.blueprint_registry import BLUEPRINT_REGISTRY
from generator.engine import load_blueprints
from catalog_routing_baseline import run

TESTS = Path(__file__).resolve().parent
CASES = json.loads((TESTS / "catalog_batch_cases.json").read_text(encoding="utf-8"))


def test_batch_routing():
    prompts = [prompt for case in CASES for prompt in case["routes"]]
    results = list(run([{"id": row["id"], "prompt": row["prompt"]} for row in prompts]))
    for expected, actual in zip(prompts, results, strict=True):
        assert actual["audit"] == [], actual
        assert actual["base"] == expected["base"], actual
        assert actual["fake_calls"] == expected["calls"], actual
        if not expected["calls"]:
            assert actual["outcome"] == "blueprint", actual
        elif expected["calls"] == ["patch"]:
            assert actual["outcome"] == "blueprint+patch", actual
        else:
            assert actual["outcome"] == "groq", actual
        assert actual["returned"] == expected["id"], actual
        assert actual["matches_catalog"], actual
    reached = {
        actual["base"] for actual in results
        if actual["returned"] == actual["base"] and actual["outcome"] in {"blueprint", "blueprint+patch"}
    }
    assert {case["id"] for case in CASES} <= reached


def test_waste_and_vaccine_phrasing_keeps_nearby_workflows_separate():
    prompts = [
        ("restaurant_waste_records", "Record how much food the restaurant threw away, on what day and for what reason."),
        ("veterinary_vaccinations", "Keep a record of the vaccines each pet received and the dates they were administered."),
        ("restaurant_food_safety", "restaurant kitchen sanitation check"),
        ("vet_clinic", "Manage vet appointments and records of pets and owners."),
        ("pharmacy", "Manage pharmacy medication prescriptions and suppliers."),
    ]
    rows = list(run([{"id": bid, "prompt": prompt} for bid, prompt in prompts]))
    for row in rows:
        assert row["base"] == row["id"] and row["matches_catalog"], row
    for row in rows[:2]:
        assert row["outcome"] == "groq" and row["fake_calls"][-1] == "full", row


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_generated_batch_workflow(case, tmp_path):
    assert BLUEPRINT_REGISTRY[case["id"]] == case["domain"]
    project = generate.generate_project(
        load_blueprints()[case["id"]].spec, tmp_path / "project", base_dir=tmp_path,
    )
    destination = project / "core" / "tests"
    check_file = (
        "generated_inventory_writeoffs_checks.py"
        if case["id"] == "inventory_writeoffs"
        else "generated_catalog_batch_checks.py"
    )
    (destination / "test_catalog_task.py").write_bytes(
        (TESTS / check_file).read_bytes(),
    )
    (destination / "catalog_task.json").write_text(json.dumps(case), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "manage.py", "test", "--noinput"], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180,
    )
    assert result.returncode == 0, result.stdout + result.stderr
