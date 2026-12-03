"""Offline routing and generated-app checks for restaurant recipes."""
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


def test_recipes_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['restaurant_recipes'] == 'restaurant'
    assert audit_blueprint(json.loads((ROOT/'blueprints/restaurant_recipes.json').read_text()), 'restaurant_recipes') == []
    results = list(run([{'id':'restaurant_recipes', 'prompt':'restaurant recipe ingredients'},
                        {'id':'restaurant_recipes', 'prompt':'record ingredient quantities for restaurant recipes'},
                        {'id':'restaurant', 'prompt':'restaurant menu orders and tables'},
                        {'id':'inventory', 'prompt':'inventory products and stock'},
                        {'id':'restaurant', 'prompt':'restaurant menu records'}]))
    assert results[0]['base'] == 'restaurant_recipes' and results[0]['outcome'] == 'blueprint+patch'
    assert results[1]['base'] == 'restaurant_recipes' and results[1]['outcome'] == 'blueprint+patch'
    assert results[2]['base'] == 'restaurant'
    assert results[3]['base'] == 'inventory'
    assert results[4]['base'] == 'restaurant' and results[4]['fake_calls'] == ['patch', 'full']


def test_generated_restaurant_recipes(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['restaurant_recipes'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_restaurant_recipes.py').write_text(
        (ROOT/'tests/generated_restaurant_recipes_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
