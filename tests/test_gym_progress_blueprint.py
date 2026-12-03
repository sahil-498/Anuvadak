"""Offline routing and generated-app checks for gym progress records."""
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


def test_gym_progress_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['gym_progress'] == 'gym'
    assert audit_blueprint(json.loads((ROOT/'blueprints/gym_progress.json').read_text()), 'gym_progress') == []
    results = list(run([{'id':'gym_progress', 'prompt':'gym member progress measurements'},
                        {'id':'gym_progress', 'prompt':'record fitness member metrics over time'},
                        {'id':'gym_progress', 'prompt':'gym member measurement'},
                        {'id':'gym', 'prompt':'gym member class enrollment records'},
                        {'id':'gym', 'prompt':'gym member records'},
                        {'id':'gym', 'prompt':'gym with trainers and members'}]))
    assert results[0]['base'] == 'gym_progress' and results[0]['fake_calls'] == ['patch', 'full']
    assert results[1]['base'] == 'gym_progress' and results[1]['fake_calls'] == ['patch', 'full']
    assert results[2]['base'] == 'gym_progress' and results[2]['outcome'] == 'blueprint+patch'
    assert results[3]['returned'] == 'gym' and results[3]['outcome'] == 'blueprint'
    assert results[4]['base'] == 'gym' and results[4]['returned'] == 'gym'
    assert results[5]['returned'] == 'gym' and results[5]['outcome'] == 'blueprint'


def test_generated_gym_progress(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['gym_progress'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_gym_progress.py').write_text(
        (ROOT/'tests/generated_gym_progress_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
