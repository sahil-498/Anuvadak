"""Offline routing and generated-app checks for warehouse damage records."""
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


def test_damage_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['warehouse_damage_reports'] == 'warehouse'
    assert audit_blueprint(json.loads((ROOT/'blueprints/warehouse_damage_reports.json').read_text()), 'warehouse_damage_reports') == []
    results = list(run([{'id':'warehouse_damage_reports', 'prompt':'warehouse damage'},
                        {'id':'warehouse', 'prompt':'warehouse inventory shipment records'}]))
    assert results[0]['base'] == 'warehouse_damage_reports'
    assert results[0]['outcome'] == 'blueprint+patch' and results[0]['matches_catalog']
    assert results[1]['base'] == 'warehouse'


def test_generated_damage_workflow(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['warehouse_damage_reports'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_warehouse_damage.py').write_text(
        (ROOT/'tests/generated_warehouse_damage_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable,'manage.py','test','--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
