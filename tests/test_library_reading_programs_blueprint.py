"""Offline routing and generated-app checks for library reading programs."""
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


def test_reading_program_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['library_reading_programs'] == 'library'
    assert audit_blueprint(json.loads((ROOT/'blueprints/library_reading_programs.json').read_text()), 'library_reading_programs') == []
    results = list(run([{'id':'library_reading_programs', 'prompt':'library reading program participation'},
                        {'id':'library_reading_programs', 'prompt':'record participant progress in library reading programs'},
                        {'id':'library', 'prompt':'library catalog books and authors'},
                        {'id':'library_circulation', 'prompt':'library circulation book loan'},
                        {'id':'library_donations', 'prompt':'library book donations'},
                        {'id':'library', 'prompt':'library member records'}]))
    assert results[0]['base'] == 'library_reading_programs' and results[0]['outcome'] == 'blueprint+patch'
    assert results[1]['base'] == 'library_reading_programs' and results[1]['fake_calls'] == ['patch', 'full']
    assert results[2]['returned'] == 'library' and results[2]['outcome'] == 'blueprint'
    assert results[3]['returned'] == 'library_circulation' and results[3]['outcome'] == 'blueprint'
    assert results[4]['base'] == 'library_donations'
    assert results[5]['returned'] == 'library' and results[5]['outcome'] == 'blueprint'


def test_generated_library_reading_programs(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['library_reading_programs'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_reading_programs.py').write_text(
        (ROOT/'tests/generated_library_reading_programs_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
