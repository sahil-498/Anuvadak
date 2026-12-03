"""Offline routing and generated-app checks for NGO donor pledges."""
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


def test_pledge_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['ngo_pledges'] == 'ngo_donations'
    assert audit_blueprint(json.loads((ROOT/'blueprints/ngo_pledges.json').read_text()), 'ngo_pledges') == []
    results = list(run([{'id':'ngo_pledges', 'prompt':'ngo donor pledge tracking'},
                        {'id':'ngo_pledges', 'prompt':'track charity donor pledge commitments'},
                        {'id':'ngo_pledges', 'prompt':'ngo donor pledge'},
                        {'id':'ngo_donations', 'prompt':'ngo donations campaign donor records'},
                        {'id':'ngo_grant_applications', 'prompt':'ngo grant application review'},
                        {'id':'ngo_donations', 'prompt':'ngo donor records'}]))
    assert results[0]['base'] == 'ngo_pledges' and results[0]['outcome'] == 'blueprint+patch'
    assert results[1]['base'] == 'ngo_pledges' and results[1]['fake_calls'] == ['patch', 'full']
    assert results[2]['base'] == 'ngo_pledges' and results[2]['outcome'] == 'blueprint+patch'
    assert results[3]['returned'] == 'ngo_donations' and results[3]['outcome'] == 'blueprint'
    assert results[4]['base'] == 'ngo_grant_applications'
    assert results[5]['base'] == 'ngo_donations' and results[5]['returned'] == 'ngo_donations'


def test_generated_ngo_pledges(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['ngo_pledges'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_ngo_pledges.py').write_text(
        (ROOT/'tests/generated_ngo_pledges_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
