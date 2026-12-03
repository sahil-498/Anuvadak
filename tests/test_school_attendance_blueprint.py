"""Offline school attendance routing and generated-project validation."""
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


def test_attendance_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['school_attendance'] == 'school'
    assert audit_blueprint(json.loads((ROOT / 'blueprints/school_attendance.json').read_text()), 'school_attendance') == []
    results = list(run([{'id':'school_attendance', 'prompt':'school class attendance'},
                        {'id':'school', 'prompt':'school student course enrollment'},
                        {'id':'school', 'prompt':'school student records'}]))
    assert results[0]['base'] == 'school_attendance'
    assert results[0]['outcome'] == 'blueprint+patch' and results[0]['matches_catalog']
    assert results[0]['fake_calls'] == ['patch']
    assert results[1]['base'] == 'school'
    assert results[2]['base'] == 'school' and results[2]['outcome'] == 'blueprint'


def test_generated_attendance(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['school_attendance'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_school_attendance.py').write_text(
        (ROOT/'tests/generated_school_attendance_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable,'manage.py','test','--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
