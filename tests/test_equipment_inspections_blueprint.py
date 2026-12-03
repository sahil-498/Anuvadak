"""Offline routing and generated-app verification for equipment inspections."""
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


def test_inspections_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['equipment_inspections'] == 'equipment_maintenance'
    assert audit_blueprint(json.loads((ROOT/'blueprints/equipment_inspections.json').read_text()), 'equipment_inspections') == []
    results = list(run([{'id':'equipment_inspections', 'prompt':'equipment inspection review'},
                        {'id':'equipment_inspections', 'prompt':'review equipment inspection findings'},
                        {'id':'equipment_maintenance', 'prompt':'equipment maintenance work orders'},
                        {'id':'inventory', 'prompt':'inventory products and stock'},
                        {'id':'equipment_inspections', 'prompt':'equipment inspection reports'}]))
    assert results[0]['base'] == 'equipment_inspections' and results[0]['matches_catalog']
    assert results[1]['base'] == 'equipment_inspections'
    assert results[2]['base'] == 'equipment_maintenance'
    assert results[3]['base'] == 'inventory'
    # A request for reports requires interpretation; this spec has no report.
    assert results[4]['outcome'] == 'mock_failed' and results[4]['fake_calls'] == ['full', 'full', 'full']


def test_generated_equipment_inspections(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['equipment_inspections'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_equipment_inspections.py').write_text(
        (ROOT/'tests/generated_equipment_inspections_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
