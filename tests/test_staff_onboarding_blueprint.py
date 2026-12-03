"""Offline routing and generated-app verification for staff onboarding tasks."""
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


def test_onboarding_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['staff_onboarding'] == 'hr'
    assert audit_blueprint(json.loads((ROOT/'blueprints/staff_onboarding.json').read_text()), 'staff_onboarding') == []
    results = list(run([{'id':'staff_onboarding', 'prompt':'employee onboarding checklist'},
                        {'id':'staff_onboarding', 'prompt':'track onboarding tasks for new staff'},
                        {'id':'hr', 'prompt':'employee department and position records'},
                        {'id':'training_completion', 'prompt':'employee training completion records'},
                        {'id':'leave_approvals', 'prompt':'employee leave requests'}]))
    assert results[0]['base'] == 'staff_onboarding'
    assert results[0]['matches_catalog']
    assert results[1]['base'] == 'staff_onboarding'
    assert results[2]['base'] == 'hr'
    assert results[3]['base'] == 'training_completion'
    assert results[4]['base'] == 'leave_approvals'


def test_generated_staff_onboarding(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['staff_onboarding'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_staff_onboarding.py').write_text(
        (ROOT/'tests/generated_staff_onboarding_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
