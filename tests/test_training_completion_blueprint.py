"""Offline catalog and generated-app checks for staff training completions."""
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


def test_training_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['training_completion'] == 'hr'
    assert audit_blueprint(json.loads((ROOT/'blueprints/training_completion.json').read_text()), 'training_completion') == []
    results = list(run([{'id':'training_completion', 'prompt':'employee training completion'},
                        {'id':'hr', 'prompt':'hr management employee records'},
                        {'id':'gym', 'prompt':'gym fitness class records'},
                        {'id':'leave_approvals', 'prompt':'hr employee leave requests'}]))
    assert results[0]['base'] == 'training_completion'
    assert results[0]['outcome'] == 'blueprint+patch' and results[0]['matches_catalog']
    assert results[1]['base'] == 'hr' and results[1]['outcome'] == 'blueprint'
    assert results[2]['base'] == 'gym' and results[3]['base'] == 'leave_approvals'


def test_generated_training_completion(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['training_completion'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_training_completion.py').write_text(
        (ROOT/'tests/generated_training_completion_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable,'manage.py','test','--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
