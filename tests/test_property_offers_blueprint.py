"""Offline routing and generated-app checks for internal property offers."""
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


def test_property_offer_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['property_offers'] == 'real_estate'
    assert audit_blueprint(json.loads((ROOT/'blueprints/property_offers.json').read_text()), 'property_offers') == []
    results = list(run([{'id':'property_offers', 'prompt':'property purchase offer review'},
                        {'id':'property_offers', 'prompt':'review buyer offers for properties'},
                        {'id':'property_offers', 'prompt':'property buyer offer'},
                        {'id':'real_estate', 'prompt':'real estate property client records'},
                        {'id':'real_estate', 'prompt':'property listing records'},
                        {'id':'real_estate', 'prompt':'property client records'}]))
    assert results[0]['base'] == 'property_offers' and results[0]['fake_calls'] == ['patch', 'full']
    assert results[1]['base'] == 'property_offers' and results[1]['fake_calls'] == ['patch', 'full']
    assert results[2]['base'] == 'property_offers' and results[2]['outcome'] == 'blueprint+patch'
    assert results[3]['returned'] == 'real_estate' and results[3]['outcome'] == 'blueprint'
    assert results[4]['base'] == 'real_estate' and results[4]['fake_calls'] == ['patch', 'full']
    assert results[5]['returned'] == 'real_estate' and results[5]['outcome'] == 'blueprint'


def test_generated_property_offers(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['property_offers'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_property_offers.py').write_text(
        (ROOT/'tests/generated_property_offers_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
