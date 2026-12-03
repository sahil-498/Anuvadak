"""Offline routing and generated-app checks for equipment calibration."""
import json
import socket
import subprocess
import sys
from pathlib import Path
from generator import generate
from generator.blueprint_registry import BLUEPRINT_REGISTRY
from generator.engine import load_blueprints
from generator.validation import audit_blueprint
from catalog_routing_baseline import run

ROOT = Path(__file__).resolve().parent.parent


def test_calibration_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['equipment_calibration'] == 'equipment_maintenance'
    assert audit_blueprint(json.loads((ROOT/'blueprints/equipment_calibration.json').read_text()), 'equipment_calibration') == []
    results = list(run([{'id':'equipment_calibration', 'prompt':'equipment calibration records'},
                        {'id':'equipment_calibration', 'prompt':'record instrument calibration measurements'},
                        {'id':'equipment_inspections', 'prompt':'review equipment inspection findings'},
                        {'id':'equipment_maintenance', 'prompt':'equipment maintenance work orders'},
                        {'id':'inventory', 'prompt':'inventory products and stock'}]))
    assert results[0]['base'] == 'equipment_calibration' and results[0]['outcome'] == 'blueprint+patch'
    assert results[1]['base'] == 'equipment_calibration' and results[1]['outcome'] == 'blueprint+patch'
    assert results[2]['base'] == 'equipment_inspections'
    assert results[3]['base'] == 'equipment_maintenance'
    assert results[4]['base'] == 'inventory'


def test_generated_equipment_calibration(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['equipment_calibration'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_calibration.py').write_text(
        (ROOT/'tests/generated_equipment_calibration_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
