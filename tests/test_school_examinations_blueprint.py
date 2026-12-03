"""Offline routing and generated-app checks for examination results."""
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


def test_examinations_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['school_examinations'] == 'school'
    assert audit_blueprint(json.loads((ROOT/'blueprints/school_examinations.json').read_text()), 'school_examinations') == []
    results = list(run([{'id':'school_examinations', 'prompt':'school examination results'},
                        {'id':'school_examinations', 'prompt':'record marks for school exams'},
                        {'id':'school', 'prompt':'school student course enrollment'},
                        {'id':'school_attendance', 'prompt':'school attendance records'},
                        {'id':'school', 'prompt':'school student records'}]))
    assert results[0]['base'] == 'school_examinations' and results[0]['fake_calls'] == ['patch', 'full']
    assert results[1]['base'] == 'school_examinations' and results[1]['outcome'] == 'blueprint+patch'
    assert results[2]['base'] == 'school'
    assert results[3]['base'] == 'school_attendance'
    assert results[4]['base'] == 'school' and results[4]['outcome'] == 'blueprint'


def test_generated_school_examinations(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['school_examinations'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_school_examinations.py').write_text(
        (ROOT/'tests/generated_school_examinations_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
