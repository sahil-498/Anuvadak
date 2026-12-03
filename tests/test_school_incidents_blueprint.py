"""Offline routing and generated-app checks for school incident records."""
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


def test_school_incident_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['school_incidents'] == 'school'
    assert audit_blueprint(json.loads((ROOT/'blueprints/school_incidents.json').read_text()), 'school_incidents') == []
    results = list(run([{'id':'school_incidents', 'prompt':'school student incident review'},
                        {'id':'school_incidents', 'prompt':'record incidents involving school students'},
                        {'id':'school_incidents', 'prompt':'school student incident'},
                        {'id':'school', 'prompt':'school student course enrollment'},
                        {'id':'school_attendance', 'prompt':'school attendance records'},
                        {'id':'school_examinations', 'prompt':'record marks for school exams'},
                        {'id':'school', 'prompt':'school student records'}]))
    assert results[0]['returned'] == 'school_incidents' and results[0]['outcome'] == 'blueprint'
    assert results[1]['base'] == 'school_incidents' and results[1]['fake_calls'] == ['patch', 'full']
    assert results[2]['returned'] == 'school_incidents' and results[2]['outcome'] == 'blueprint'
    assert results[3]['returned'] == 'school' and results[3]['outcome'] == 'blueprint'
    assert results[4]['base'] == 'school_attendance'
    assert results[5]['base'] == 'school_examinations'
    assert results[6]['returned'] == 'school' and results[6]['outcome'] == 'blueprint'


def test_generated_school_incidents(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['school_incidents'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_school_incidents.py').write_text(
        (ROOT/'tests/generated_school_incidents_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
