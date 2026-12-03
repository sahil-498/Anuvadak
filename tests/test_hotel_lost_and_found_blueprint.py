"""Offline routing and generated-app checks for hotel lost and found."""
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


def test_lost_found_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['hotel_lost_and_found'] == 'hotel'
    assert audit_blueprint(json.loads((ROOT/'blueprints/hotel_lost_and_found.json').read_text()), 'hotel_lost_and_found') == []
    results = list(run([{'id':'hotel_lost_and_found', 'prompt':'hotel lost and found'},
                        {'id':'hotel_lost_and_found', 'prompt':'record hotel found items and claimants'},
                        {'id':'hotel', 'prompt':'hotel room guest records'},
                        {'id':'hostel', 'prompt':'hostel room guest records'},
                        {'id':'hotel', 'prompt':'hotel guest records'}]))
    assert results[0]['base'] == 'hotel_lost_and_found' and results[0]['fake_calls'] == ['patch', 'full']
    assert results[1]['base'] == 'hotel_lost_and_found' and results[1]['outcome'] == 'blueprint+patch'
    assert results[2]['returned'] == 'hotel' and results[2]['outcome'] == 'blueprint'
    assert results[3]['returned'] == 'hostel' and results[3]['outcome'] == 'blueprint'
    assert results[4]['returned'] == 'hotel' and results[4]['outcome'] == 'blueprint'


def test_generated_hotel_lost_and_found(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['hotel_lost_and_found'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_lost_found.py').write_text(
        (ROOT/'tests/generated_hotel_lost_and_found_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
