"""Offline routing and generated-app checks for support article review."""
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


def test_support_article_audit_and_routing(monkeypatch):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    assert BLUEPRINT_REGISTRY['support_article_review'] == 'helpdesk_tickets'
    assert audit_blueprint(json.loads((ROOT/'blueprints/support_article_review.json').read_text()), 'support_article_review') == []
    results = list(run([{'id':'support_article_review', 'prompt':'support article review'},
                        {'id':'support_article_review', 'prompt':'submit support articles for publication'},
                        {'id':'support_article_review', 'prompt':'helpdesk article submit'},
                        {'id':'helpdesk_tickets', 'prompt':'helpdesk support ticket records'},
                        {'id':'helpdesk_tickets', 'prompt':'customer support requests'},
                        {'id':'helpdesk_tickets', 'prompt':'support records'}]))
    assert results[0]['base'] == 'support_article_review' and results[0]['fake_calls'] == ['patch', 'full']
    assert results[1]['base'] == 'support_article_review' and results[1]['fake_calls'] == ['patch', 'full']
    assert results[2]['base'] == 'support_article_review' and results[2]['outcome'] == 'blueprint+patch'
    assert results[3]['base'] == 'helpdesk_tickets' and results[3]['fake_calls'] == ['patch', 'full']
    assert results[4]['base'] == 'helpdesk_tickets' and results[4]['fake_calls'] == ['patch', 'full']
    assert results[5]['base'] == 'helpdesk_tickets' and results[5]['fake_calls'] == ['patch', 'full']


def test_generated_support_article_review(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['support_article_review'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_support_article_review.py').write_text(
        (ROOT/'tests/generated_support_article_review_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
