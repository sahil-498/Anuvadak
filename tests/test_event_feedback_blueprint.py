"""Offline routing and generated-app checks for event feedback."""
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


def test_event_feedback_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['event_feedback'] == 'event_planning'
    assert audit_blueprint(json.loads((ROOT/'blueprints/event_feedback.json').read_text()), 'event_feedback') == []
    results = list(run([{'id':'event_feedback', 'prompt':'event attendee feedback records'},
                        {'id':'event_feedback', 'prompt':'record attendee ratings after an event'},
                        {'id':'event_feedback', 'prompt':'event feedback attendee'},
                        {'id':'event_planning', 'prompt':'event planning venue records'},
                        {'id':'event_planning', 'prompt':'event attendee records'}]))
    assert results[0]['base'] == 'event_feedback' and results[0]['outcome'] == 'blueprint+patch'
    assert results[1]['base'] == 'event_feedback' and results[1]['fake_calls'] == ['patch', 'full']
    assert results[2]['base'] == 'event_feedback' and results[2]['outcome'] == 'blueprint+patch'
    assert results[3]['base'] == 'event_planning' and results[3]['returned'] == 'event_planning'
    assert results[4]['base'] == 'event_planning' and results[4]['returned'] == 'event_planning'


def test_generated_event_feedback(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['event_feedback'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_event_feedback.py').write_text(
        (ROOT/'tests/generated_event_feedback_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
