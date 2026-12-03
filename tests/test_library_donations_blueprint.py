"""Offline catalog and generated-app checks for library donation intake."""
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


def test_donations_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['library_donations'] == 'library'
    assert audit_blueprint(json.loads((ROOT/'blueprints/library_donations.json').read_text()), 'library_donations') == []
    results = list(run([{'id':'library_donations', 'prompt':'library book donations'},
                        {'id':'library', 'prompt':'library catalog books and authors'},
                        {'id':'library_circulation', 'prompt':'library circulation book loan'},
                        {'id':'ngo_donations', 'prompt':'charity donations'}]))
    assert results[0]['base'] == 'library_donations'
    assert results[0]['outcome'] == 'blueprint+patch' and results[0]['matches_catalog']
    assert results[1]['base'] == 'library' and results[1]['outcome'] == 'blueprint'
    assert results[2]['base'] == 'library_circulation' and results[3]['base'] == 'ngo_donations'


def test_generated_library_donations(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['library_donations'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_library_donations.py').write_text(
        (ROOT/'tests/generated_library_donations_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable,'manage.py','test','--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
