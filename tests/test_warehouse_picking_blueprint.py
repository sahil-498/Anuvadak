"""Offline routing and generated-app checks for warehouse picking."""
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


def test_picking_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['warehouse_picking'] == 'warehouse'
    assert audit_blueprint(json.loads((ROOT/'blueprints/warehouse_picking.json').read_text()), 'warehouse_picking') == []
    results = list(run([{'id':'warehouse_picking', 'prompt':'warehouse order picking'},
                        {'id':'warehouse_picking', 'prompt':'record items picked for warehouse orders'},
                        {'id':'warehouse_picking', 'prompt':'pick orders in warehouse'},
                        {'id':'warehouse', 'prompt':'warehouse inventory shipment records'},
                        {'id':'inventory', 'prompt':'inventory products and stock'},
                        {'id':'courier', 'prompt':'courier package delivery tracking'},
                        {'id':'warehouse', 'prompt':'warehouse orders'}]))
    assert results[0]['base'] == 'warehouse_picking' and results[0]['fake_calls'] == ['patch', 'full']
    assert results[1]['base'] == 'warehouse_picking' and results[1]['fake_calls'] == ['patch', 'full']
    assert results[2]['base'] == 'warehouse_picking' and results[2]['outcome'] == 'blueprint+patch'
    assert results[3]['base'] == 'warehouse'
    assert results[4]['base'] == 'inventory'
    assert results[5]['base'] == 'courier'
    # A vague request does not silently receive the specialized picking spec.
    assert results[6]['fake_calls'] == ['patch', 'full']


def test_generated_warehouse_picking(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['warehouse_picking'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_warehouse_picking.py').write_text(
        (ROOT/'tests/generated_warehouse_picking_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
