"""Generate Bookstore with linked customer reads and run its checks offline."""
import socket
import subprocess
import sys
from pathlib import Path
from generator import generate
from generator.engine import load_blueprints
from catalog_routing_baseline import run

ROOT = Path(__file__).resolve().parent.parent


def test_customer_order_writes_do_not_silently_use_read_only_blueprint():
    result = list(run([{'id': 'bookstore', 'prompt': 'customers can create and edit their own bookstore orders'}]))[0]
    assert result['outcome'] == 'mock_failed'
    assert result['fake_calls'] == ['full', 'full', 'full']


def test_generated_bookstore_customer_scope(monkeypatch, tmp_path):
    def block(*args, **kwargs): raise AssertionError('Network access attempted')
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', block)
    monkeypatch.setattr(socket.socket, 'connect', block)
    monkeypatch.setattr(socket, 'create_connection', block)
    project = generate.generate_project(load_blueprints()['bookstore'].spec, tmp_path/'project', base_dir=tmp_path)
    (project/'core/tests/test_bookstore_account_scope.py').write_text(
        (ROOT/'tests/generated_bookstore_account_scope_checks.py').read_text(), encoding='utf8')
    result = subprocess.run([sys.executable, 'manage.py', 'test', '--noinput'], cwd=project,
        env=generate._generated_project_env(), capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
