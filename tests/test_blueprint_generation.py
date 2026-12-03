"""Every shipped domain blueprint must produce a runnable Django project."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from generator import generate
from generator.generate import generate_project
from generator.spec_schema import BlueprintWrapper


BLUEPRINTS = Path(__file__).resolve().parents[1] / "blueprints"


@pytest.mark.parametrize("path", sorted(BLUEPRINTS.glob("*.json")), ids=lambda path: path.stem)
def test_shipped_blueprint_generates_and_migrates(path, tmp_path):
    blueprint = BlueprintWrapper.model_validate(json.loads(path.read_text(encoding="utf-8")))
    output = generate_project(blueprint.spec, tmp_path / blueprint.id, base_dir=tmp_path)
    for command in (["check"], ["migrate", "--noinput"]):
        result = subprocess.run([sys.executable, "manage.py", *command], cwd=output,
                                capture_output=True, text=True, timeout=60, env=generate._generated_project_env())
        assert result.returncode == 0, result.stdout + result.stderr
