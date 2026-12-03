"""Offline routing and generated-app checks for purchase requisitions."""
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


def test_purchase_requisitions_audit_and_routing(monkeypatch):
    def block(*args, **kwargs):
        raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['purchase_requisitions'] == 'inventory'
    data = json.loads((ROOT / 'blueprints/purchase_requisitions.json').read_text())
    assert audit_blueprint(data, 'purchase_requisitions') == []
    cases = [
        {'id': 'purchase_requisitions', 'prompt': 'purchase requisition approval'},
        {'id': 'purchase_requisitions', 'prompt': 'inventory supplier requisition'},
        {'id': 'inventory', 'prompt': 'inventory management stock tracker'},
    ]
    results = list(run(cases))
    assert results[0]['classifier'] == 'inventory'
    assert results[0]['base'] == 'purchase_requisitions'
    assert results[0]['outcome'] == 'groq' and results[0]['fake_calls'] == ['patch', 'full']
    assert results[1]['base'] == 'purchase_requisitions'
    assert results[1]['outcome'] == 'blueprint+patch' and results[1]['matches_catalog']
    assert results[1]['fake_calls'] == ['patch']
    assert results[2]['base'] == 'inventory'


def test_generated_purchase_requisition_workflow(monkeypatch, tmp_path):
    def block(*args, **kwargs):
        raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    spec = load_blueprints()['purchase_requisitions'].spec
    project = generate.generate_project(spec, tmp_path / 'project', base_dir=tmp_path)
    (project / 'core/tests/test_purchase_requisitions.py').write_text(
        (ROOT / 'tests/generated_purchase_requisitions_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
