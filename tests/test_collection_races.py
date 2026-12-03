"""Independent generated-project races against a temporary SQLite database."""
import json
import subprocess
import sys
from pathlib import Path

from generator import generate
from generator.spec_schema import AppSpec

ROOT = Path(__file__).resolve().parent.parent


def test_child_mutation_and_confirmation_races(tmp_path):
    raw = json.loads((ROOT / "examples/sales_inventory.json").read_text(encoding="utf-8"))
    project = generate.generate_project(AppSpec.model_validate(raw), tmp_path / "sales", base_dir=tmp_path)
    (project / "core/tests/test_collection_races.py").write_text(
        (ROOT / "tests/generated_collection_races.py").read_text(encoding="utf-8"), encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_collection_races", "--noinput", "-v", "2"],
                            cwd=project, env=generate._generated_project_env(), text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
