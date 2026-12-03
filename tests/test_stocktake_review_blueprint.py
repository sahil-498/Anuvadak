"""Offline routing and generated-app verification for physical stocktake review."""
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


def test_stocktake_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['stocktake_review'] == 'inventory'
    assert audit_blueprint(json.loads((ROOT/'blueprints/stocktake_review.json').read_text()), 'stocktake_review') == []
    results = list(run([{'id':'stocktake_review', 'prompt':'inventory stocktake review'},
                        {'id':'stocktake_review', 'prompt':'review physical inventory counts'},
                        {'id':'inventory', 'prompt':'inventory products and stock'},
                        {'id':'inventory_receipts', 'prompt':'inventory supplier receipts'},
                        {'id':'warehouse', 'prompt':'warehouse inventory shipment records'},
                        {'id':'inventory', 'prompt':'inventory item records'}]))
    assert results[0]['base'] == 'stocktake_review'
    assert results[0]['outcome'] == 'blueprint+patch' and results[0]['matches_catalog']
    assert results[1]['base'] == 'stocktake_review' and results[1]['outcome'] == 'blueprint+patch'
    assert results[2]['base'] == 'inventory'
    assert results[3]['base'] == 'inventory_receipts'
    assert results[4]['base'] == 'warehouse'
    assert results[5]['base'] != 'stocktake_review' and results[5]['fake_calls'] == ['patch', 'full']


def test_generated_stocktake_review(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['stocktake_review'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_stocktake_review.py').write_text(
        (ROOT/'tests/generated_stocktake_review_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
