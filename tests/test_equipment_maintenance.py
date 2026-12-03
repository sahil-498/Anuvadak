"""Offline coverage for the equipment maintenance blueprint."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from generator.engine import TfidfFallback, load_blueprints
from generator.generate import generate_project, _generated_project_env
from generator.spec_schema import BlueprintWrapper
from generator.validation import audit_blueprint

ROOT = Path(__file__).resolve().parent.parent


def test_blueprint_validates_and_passes_audit():
    raw = json.loads((ROOT / 'blueprints/equipment_maintenance.json').read_text(encoding='utf-8'))
    BlueprintWrapper.model_validate(raw)
    assert audit_blueprint(raw, 'equipment_maintenance') == []


@pytest.mark.parametrize('prompt,expected', [
    ('equipment maintenance work orders', 'equipment_maintenance'),
    ('asset repair tracking', 'equipment_maintenance'),
    ('equipment service management', 'equipment_maintenance'),
    ('inventory management stock tracker', 'inventory'),
    ('warehouse stock control', 'warehouse'),
])
def test_tfidf_retrieval(prompt, expected):
    assert TfidfFallback(load_blueprints()).best(prompt)[0] == expected


def test_generated_workflow_and_project_tests(tmp_path):
    bp = load_blueprints()['equipment_maintenance']
    project = generate_project(bp.spec, tmp_path / 'maintenance', base_dir=tmp_path)
    (project / 'core/tests/test_maintenance.py').write_text(
        (ROOT / 'tests/generated_maintenance_checks.py').read_text(encoding='utf-8'), encoding='utf-8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
                            env=_generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr


def test_unavailable_classifier_can_serve_high_confidence_blueprint_without_provider(tmp_path, monkeypatch):
    from generator.llm import generate_spec
    class NoNLP:
        ready = False
    class NoProvider:
        name = "blocked"
        model = ""
        last_tokens = None
        def generate(self, **kwargs):
            raise AssertionError("Provider must not be called")
    monkeypatch.setenv("HIGH_THRESHOLD", "0.8")
    spec, info = generate_spec("equipment maintenance work orders", "midnight", nlp=NoNLP(),
        providers=[NoProvider()], cache_dir=tmp_path / "cache", stats_file=tmp_path / "stats",
        candidates_dir=tmp_path / "candidates")
    assert spec.app_name == "EquipmentMaintenance"
    assert info["source"] == "blueprint"
