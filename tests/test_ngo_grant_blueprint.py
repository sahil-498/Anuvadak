"""Offline cross-domain routing and generated workflow checks for grant review."""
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


def test_grant_audit_and_cross_domain_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['ngo_grant_applications'] == 'ngo_donations'
    assert audit_blueprint(json.loads((ROOT/'blueprints/ngo_grant_applications.json').read_text()), 'ngo_grant_applications') == []
    results = list(run([{'id':'ngo_grant_applications', 'prompt':'ngo grant application review'},
                        {'id':'ngo_grant_applications', 'prompt':'ngo program funder grant'},
                        {'id':'college_admissions', 'prompt':'college admission application review'},
                        {'id':'college_admissions', 'prompt':'ngo grant application review and college admissions'},
                        {'id':'ngo_donations', 'prompt':'ngo donations campaign donor records'},
                        {'id':'equipment_maintenance', 'prompt':'equipment maintenance work orders'},
                        {'id':'clinic', 'prompt':'clinic patients can only see their own appointments'}]))
    assert results[0]['classifier'] == 'college_admissions' and results[0]['base'] == 'ngo_grant_applications'
    assert results[0]['outcome'] == 'groq' and results[0]['fake_calls'] == ['patch', 'full']
    assert results[1]['base'] == 'ngo_grant_applications' and results[1]['outcome'] == 'blueprint+patch'
    assert results[2]['returned'] == 'college_admissions' and results[2]['outcome'] == 'blueprint'
    assert results[3]['outcome'] != 'blueprint' and 'full' in results[3]['fake_calls']
    assert results[4]['returned'] == 'ngo_donations' and results[4]['outcome'] == 'blueprint'
    assert results[5]['base'] == 'equipment_maintenance'
    assert results[6]['outcome'] != 'blueprint' and 'full' in results[6]['fake_calls']
    assert results[6]['matches_catalog']


def test_generated_grant_workflow(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['ngo_grant_applications'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_grants.py').write_text(
        (ROOT/'tests/generated_ngo_grant_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
