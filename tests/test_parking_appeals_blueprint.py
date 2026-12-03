"""Offline routing and generated-app checks for parking appeals."""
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


def test_parking_appeals_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['parking_appeals'] == 'parking'
    assert audit_blueprint(json.loads((ROOT/'blueprints/parking_appeals.json').read_text()), 'parking_appeals') == []
    results = list(run([{'id':'parking_appeals', 'prompt':'parking violation appeal review'},
                        {'id':'parking_appeals', 'prompt':'submit parking appeals for manager decisions'},
                        {'id':'parking_appeals', 'prompt':'parking violation appeal'},
                        {'id':'parking', 'prompt':'parking lot vehicle records'},
                        {'id':'parking_permits', 'prompt':'parking permit applications'},
                        {'id':'parking', 'prompt':'parking vehicle records'}]))
    assert results[0]['base'] == 'parking_appeals' and results[0]['fake_calls'] == ['patch', 'full']
    assert results[1]['base'] == 'parking_appeals' and results[1]['fake_calls'] == ['patch', 'full']
    assert results[2]['base'] == 'parking_appeals' and results[2]['outcome'] == 'blueprint+patch'
    assert results[3]['returned'] == 'parking' and results[3]['outcome'] == 'blueprint'
    assert results[4]['base'] == 'parking_permits'
    assert results[5]['returned'] == 'parking' and results[5]['outcome'] == 'blueprint'


def test_generated_parking_appeals(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['parking_appeals'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_parking_appeals.py').write_text(
        (ROOT/'tests/generated_parking_appeals_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
