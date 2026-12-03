"""Offline routing and generated workflow checks for supplier qualification."""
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


def test_supplier_qualification_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['supplier_qualification'] == 'inventory'
    assert audit_blueprint(json.loads((ROOT/'blueprints/supplier_qualification.json').read_text()), 'supplier_qualification') == []
    results = list(run([{'id':'supplier_qualification', 'prompt':'supplier qualification assessment'},
                        {'id':'supplier_qualification', 'prompt':'assess supplier against qualification criteria'},
                        {'id':'inventory', 'prompt':'inventory products and stock'},
                        {'id':'purchase_requisitions', 'prompt':'purchase requisitions'},
                        {'id':'inventory', 'prompt':'supplier and product records'}]))
    assert results[0]['base'] == 'supplier_qualification'
    assert results[0]['outcome'] == 'blueprint+patch' and results[0]['matches_catalog']
    assert results[1]['base'] == 'supplier_qualification' and results[1]['fake_calls'] == ['patch', 'full']
    assert results[2]['base'] == 'inventory'
    assert results[3]['base'] == 'purchase_requisitions'
    assert results[4]['base'] == 'inventory'


def test_generated_supplier_qualification(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['supplier_qualification'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_supplier_qualification.py').write_text(
        (ROOT/'tests/generated_supplier_qualification_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
