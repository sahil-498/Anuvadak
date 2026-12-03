"""Production settings checks in fresh offline subprocesses and temporary paths."""
import json
import re
import sqlite3
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = """
import socket, dotenv, dotenv.main
def blocked(*args, **kwargs):
    raise RuntimeError('network or dotenv access blocked')
dotenv.load_dotenv = dotenv.main.load_dotenv = blocked
socket.create_connection = socket.getaddrinfo = blocked
socket.socket.connect = socket.socket.connect_ex = socket.socket.sendto = blocked
"""


@pytest.fixture
def prod_env(tmp_path):
    env = {
        'DJANGO_SETTINGS_MODULE': 'web.settings_production',
        'DJANGO_SECRET_KEY': 'synthetic-production-test-secret-0123456789-ABCDEFGHIJKLMNOPQRSTUVWXYZ',
        'ALLOWED_HOSTS': 'app.example.test,localhost',
        'CSRF_TRUSTED_ORIGINS': 'https://app.example.test,https://admin.example.test:8443',
        'APPFORGE_PORTAL_DB': str(tmp_path / 'portal.sqlite3'),
        'APPFORGE_ARTIFACT_ROOT': str(tmp_path / 'private'),
        'APPFORGE_TERMINAL_DB': str(tmp_path / 'terminal.sqlite3'),
        'APPFORGE_STATIC_ROOT': str(tmp_path / 'static'),
        'APPFORGE_TRUSTED_PROXY_IPS': '127.0.0.1,2001:db8::1',
        'APPFORGE_HSTS_SECONDS': '31536000',
        'PYTHONIOENCODING': 'utf-8',
        'PYTHONPATH': str(ROOT),
        'TEMP': str(tmp_path), 'TMP': str(tmp_path),
    }
    if sys.platform == 'win32':
        env.update({'SystemRoot': r'C:\Windows', 'WINDIR': r'C:\Windows', 'PATH': r'C:\Windows\System32'})
    return env


def run_python(code, env):
    return subprocess.run([sys.executable, '-c', BOOTSTRAP + '\n' + code], cwd=ROOT,
                          env=env, text=True, capture_output=True, timeout=90)


def test_production_mail_backend_selection(prod_env):
    result = run_python('from web.settings_production import MAILERS; '
                        'assert MAILERS["default"]["BACKEND"] == "django.core.mail.backends.smtp.EmailBackend"', prod_env)
    assert result.returncode == 0, result.stderr
    prod_env.update(APPFORGE_EMAIL_BACKEND='brevo', APPFORGE_BREVO_API_KEY='fake-test-key',
                    APPFORGE_FROM_EMAIL='sender@example.test')
    result = run_python('from web.settings_production import MAILERS, DEFAULT_FROM_EMAIL; '
                        'assert MAILERS["default"]["BACKEND"] == "web.email_backends.BrevoEmailBackend"; '
                        'assert MAILERS["default"]["OPTIONS"]["api_key"] == "fake-test-key"; '
                        'assert DEFAULT_FROM_EMAIL == "sender@example.test"', prod_env)
    assert result.returncode == 0, result.stderr
    prod_env.update(APPFORGE_EMAIL_BACKEND='gmail', APPFORGE_GMAIL_CREDENTIALS_FILE='C:/private/token.json')
    result = run_python('from web.settings_production import MAILERS; '
                        'assert MAILERS["default"]["BACKEND"] == "web.email_backends.GmailEmailBackend"; '
                        'assert MAILERS["default"]["OPTIONS"]["credentials_file"] == "C:/private/token.json"', prod_env)
    assert result.returncode == 0, result.stderr
    prod_env['APPFORGE_EMAIL_BACKEND'] = 'unknown'
    assert run_python('import web.settings_production', prod_env).returncode != 0


@pytest.mark.parametrize('name,value', [
    ('DJANGO_SECRET_KEY', ''), ('DJANGO_SECRET_KEY', 'too-short'),
    ('DJANGO_SECRET_KEY', 'django-insecure-' + '0123456789' * 6),
    ('DJANGO_SECRET_KEY', 'replace-me-' + '0123456789' * 6),
    ('ALLOWED_HOSTS', ''), ('ALLOWED_HOSTS', '*'), ('ALLOWED_HOSTS', 'https://example.test'),
    ('CSRF_TRUSTED_ORIGINS', 'http://example.test'),
    ('CSRF_TRUSTED_ORIGINS', 'https://example.test/path'),
    ('APPFORGE_PORTAL_DB', ''), ('APPFORGE_ARTIFACT_ROOT', 'relative'),
    ('APPFORGE_TERMINAL_DB', ''), ('APPFORGE_TRUSTED_PROXY_IPS', '0.0.0.0/0'),
    ('APPFORGE_HSTS_SECONDS', '-1'),
])
def test_invalid_configuration_is_rejected(prod_env, name, value):
    prod_env[name] = value
    result = run_python('import web.settings_production', prod_env)
    assert result.returncode != 0
    assert 'ImproperlyConfigured' in result.stderr


def test_database_and_static_paths_cannot_overlap(prod_env):
    prod_env['APPFORGE_TERMINAL_DB'] = prod_env['APPFORGE_PORTAL_DB']
    assert run_python('import web.settings_production', prod_env).returncode != 0
    prod_env['APPFORGE_TERMINAL_DB'] = str(Path(prod_env['APPFORGE_PORTAL_DB']).with_name('terminal.sqlite3'))
    prod_env['APPFORGE_ARTIFACT_ROOT'] = str(Path(prod_env['APPFORGE_STATIC_ROOT']) / 'private')
    assert run_python('import web.settings_production', prod_env).returncode != 0


def test_production_postgres_uses_private_schema_and_verified_tls(prod_env, tmp_path):
    cert = tmp_path / 'ca.pem'
    cert.write_text('placeholder')
    prod_env.update(APPFORGE_POSTGRES_HOST='db.example.test', APPFORGE_POSTGRES_DB='portal',
                    APPFORGE_POSTGRES_USER='portal_user', APPFORGE_POSTGRES_PASSWORD='test-password',
                    APPFORGE_POSTGRES_SCHEMA='appforge_portal', APPFORGE_POSTGRES_SSLROOTCERT=str(cert))
    result = run_python('from web.settings_production import DATABASES; '
                        'assert DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"; '
                        'assert DATABASES["default"]["OPTIONS"]["sslmode"] == "verify-full"; '
                        'assert DATABASES["default"]["OPTIONS"]["options"] == "-c search_path=appforge_portal"', prod_env)
    assert result.returncode == 0, result.stderr


def test_production_web_and_worker_share_postgres_settings(prod_env, tmp_path):
    cert = tmp_path / 'ca.pem'
    cert.write_text('placeholder')
    prod_env.update(APPFORGE_POSTGRES_HOST='db.example.test', APPFORGE_POSTGRES_DB='portal',
                    APPFORGE_POSTGRES_USER='portal_user', APPFORGE_POSTGRES_PASSWORD='test-password',
                    APPFORGE_POSTGRES_SCHEMA='appforge_portal', APPFORGE_POSTGRES_SSLROOTCERT=str(cert))
    result = run_python('from django.core.wsgi import get_wsgi_application; get_wsgi_application(); '
                        'from django.conf import settings; from web.management.commands.run_appforge_worker import Command; '
                        'assert Command and settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"; '
                        'assert settings.DATABASES["default"]["OPTIONS"]["sslmode"] == "verify-full"', prod_env)
    assert result.returncode == 0, result.stderr


def test_production_hosts_origins_cookies_paths_and_proxy(prod_env):
    code = r'''
import json, django
django.setup()
from django.conf import settings
from django.test import RequestFactory
from web.proxy import TrustedProxyMiddleware
from django.core.exceptions import DisallowedHost
r = RequestFactory()
m = TrustedProxyMiddleware(lambda request: request.is_secure())
trusted = m(r.get('/', REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_PROTO='https'))
untrusted = m(r.get('/', REMOTE_ADDR='198.51.100.7', HTTP_X_FORWARDED_PROTO='https'))
malformed = m(r.get('/', REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_PROTO='https,http'))
host = r.get('/', HTTP_HOST='app.example.test').get_host()
try:
    r.get('/', HTTP_HOST='unlisted.example.test').get_host()
except DisallowedHost:
    rejected = True
else:
    rejected = False
print(json.dumps({'debug': settings.DEBUG, 'hosts': settings.ALLOWED_HOSTS,
  'origins': settings.CSRF_TRUSTED_ORIGINS, 'session_secure': settings.SESSION_COOKIE_SECURE,
  'csrf_secure': settings.CSRF_COOKIE_SECURE, 'portal': str(settings.DATABASES['default']['NAME']),
  'terminal': str(settings.TERMINAL_SQL_DATABASE), 'artifacts': str(settings.MEDIA_ROOT),
  'trusted': trusted, 'untrusted': untrusted, 'malformed': malformed, 'host': host, 'rejected': rejected}))
'''
    prod_env['DEBUG'] = 'True'
    result = run_python(code, prod_env)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data['debug'] is False and data['session_secure'] and data['csrf_secure']
    assert data['hosts'] == ['app.example.test', 'localhost']
    assert data['origins'] == ['https://app.example.test', 'https://admin.example.test:8443']
    assert data['portal'] == prod_env['APPFORGE_PORTAL_DB']
    assert data['terminal'] == prod_env['APPFORGE_TERMINAL_DB']
    assert data['artifacts'] == prod_env['APPFORGE_ARTIFACT_ROOT']
    assert data['trusted'] and not data['untrusted'] and not data['malformed']
    assert data['host'] == 'app.example.test' and data['rejected']


def test_without_trusted_proxy_forwarded_scheme_is_ignored(prod_env):
    prod_env['APPFORGE_TRUSTED_PROXY_IPS'] = ''
    code = """import django; django.setup()
from django.test import RequestFactory
from web.proxy import TrustedProxyMiddleware
request = RequestFactory().get('/', REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_PROTO='https')
assert not TrustedProxyMiddleware(lambda r: r.is_secure())(request)
"""
    result = run_python(code, prod_env)
    assert result.returncode == 0, result.stderr


def test_csrf_origins_and_secure_cookie_are_enforced(prod_env):
    code = r'''
import django
django.setup()
from django.core.management import call_command
call_command('migrate', verbosity=0, interactive=False)
from django.test import Client
c = Client(enforce_csrf_checks=True, HTTP_HOST='app.example.test')
response = c.get('/accounts/login/', secure=True)
assert response.status_code == 200
assert c.cookies['csrftoken']['secure']
token = c.cookies['csrftoken'].value
good = c.post('/accounts/login/', {'csrfmiddlewaretoken': token}, secure=True, HTTP_ORIGIN='https://admin.example.test:8443')
bad = c.post('/accounts/login/', {'csrfmiddlewaretoken': token}, secure=True, HTTP_ORIGIN='https://untrusted.example.test')
assert good.status_code == 200
assert bad.status_code == 403
'''
    result = run_python(code, prod_env)
    assert result.returncode == 0, result.stderr


def test_deploy_check_and_collectstatic_in_temporary_root(prod_env):
    code = """import django; django.setup()
from django.core.management import call_command
call_command('check', deploy=True)
call_command('collectstatic', interactive=False, verbosity=0)
"""
    result = run_python(code, prod_env)
    assert result.returncode == 0, result.stderr
    # Subdomain HSTS and preload are deliberately opt-in policy decisions.
    assert set(re.findall(r'security\.W\d+', result.stderr)) == {'security.W005', 'security.W021'}
    assert (Path(prod_env['APPFORGE_STATIC_ROOT']) / 'web' / 'js').is_dir()
    database = Path(prod_env['APPFORGE_PORTAL_DB'])
    if database.exists():
        with sqlite3.connect(database) as connection:
            assert connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall() == []


def test_hsts_disabled_warning_is_explicit(prod_env):
    prod_env.pop('APPFORGE_HSTS_SECONDS')
    result = run_python("import django; django.setup()\nfrom django.core.management import call_command\ncall_command('check', deploy=True)", prod_env)
    assert result.returncode == 0, result.stderr
    assert set(re.findall(r'security\.W\d+', result.stderr)) == {'security.W004'}


def test_wsgi_defaults_to_hosted_profile(prod_env):
    prod_env.pop("DJANGO_SETTINGS_MODULE")
    code = "from web.wsgi import application; from django.conf import settings; assert settings.SETTINGS_MODULE == 'web.settings_production'"
    result = run_python(code, prod_env)
    assert result.returncode == 0, result.stderr
    prod_env.pop("DJANGO_SECRET_KEY")
    result = run_python(code, prod_env)
    assert "DJANGO_SECRET_KEY must be a strong non-development secret" in result.stderr


def test_hosted_admin_requires_mfa_and_shares_the_login_budget(prod_env):
    prod_env.update(APPFORGE_AUTH_ATTEMPTS="20", APPFORGE_ACCOUNT_AUTH_ATTEMPTS="2")
    code = """
import django
django.setup()
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
call_command('migrate', verbosity=0, interactive=False)
user_model = get_user_model()
admin = user_model.objects.create_superuser('test-staff', 'staff@example.test', 'only-test-credentials')
regular = user_model.objects.create_user('test-normal', password='only-test-credentials')
device = StaticDevice.objects.create(user=admin, name='bootstrap')
token = StaticToken.objects.create(device=device, token=StaticToken.random_token())
client = Client(HTTP_HOST='app.example.test')
client.force_login(regular)
assert client.get('/workbench/', secure=True).status_code == 200
client.force_login(admin)
assert client.get('/workbench/', secure=True).url.startswith('/admin/login/?next=')
assert client.get('/admin/', secure=True).url.startswith('/admin/login/?next=')
assert b'otp_token' in client.get('/admin/login/', secure=True).content
response = client.post('/admin/login/', {'username': admin.username, 'password': 'only-test-credentials'}, secure=True, REMOTE_ADDR='203.0.113.1')
assert response.status_code == 200
assert device.persistent_id.encode() in response.content and b'only-test-credentials' not in response.content
password_session = client.session.session_key
response = client.post('/admin/login/', {'username': admin.username, 'password': 'only-test-credentials',
                                         'otp_token': token.token, 'otp_device': device.persistent_id},
                       secure=True, REMOTE_ADDR='203.0.113.2')
assert response.status_code == 302
assert client.session.session_key != password_session
assert client.get('/workbench/', secure=True).status_code == 200
assert client.get('/admin/', secure=True).status_code == 200
assert not StaticToken.objects.filter(pk=token.pk).exists()
device.delete()
assert client.get('/workbench/', secure=True).url.startswith('/admin/login/?next=')
other_client = Client(HTTP_HOST='app.example.test')
response = other_client.post('/accounts/login/', {'username': admin.email, 'password': 'wrong'}, secure=True, REMOTE_ADDR='203.0.113.3')
assert response.status_code == 429
assert other_client.get('/accounts/password/reset/', secure=True).status_code == 404
assert Client(HTTP_HOST='app.example.test', enforce_csrf_checks=True).post('/admin/login/', {'username': admin.username},
                                                                       secure=True).status_code == 403
"""
    result = run_python(code, prod_env)
    assert result.returncode == 0, result.stderr


def test_hosted_login_uses_only_proxy_validated_client_addresses(prod_env):
    prod_env.update(APPFORGE_AUTH_ATTEMPTS="1", APPFORGE_ACCOUNT_AUTH_ATTEMPTS="10")
    code = """
import django
django.setup()
from django.core.management import call_command
from django.test import Client
call_command('migrate', verbosity=0, interactive=False)
client = Client(HTTP_HOST='app.example.test')
for username, address, expected in [('one', '203.0.113.10', 200), ('two', '203.0.113.10', 429), ('two', '203.0.113.11', 200)]:
    assert client.post('/accounts/login/', {'username': username, 'password': 'wrong'},
                       REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_PROTO='https',
                       HTTP_X_FORWARDED_FOR=address).status_code == expected
for claimed, expected in [('203.0.113.10', 200), ('203.0.113.11', 429)]:
    assert client.post('/accounts/login/', {'username': 'three', 'password': 'wrong'}, secure=True,
                       REMOTE_ADDR='192.0.2.1', HTTP_X_FORWARDED_FOR=claimed).status_code == expected
"""
    result = run_python(code, prod_env)
    assert result.returncode == 0, result.stderr


def test_generated_hosted_security_and_password_reset(tmp_path, prod_env):
    from generator.generate import generate_project
    from generator.spec_schema import AppSpec

    spec = AppSpec.model_validate_json((ROOT / "examples/library.json").read_text(encoding="utf-8"))
    project = generate_project(spec, tmp_path / "generated", base_dir=tmp_path)
    prod_env.pop("DJANGO_SETTINGS_MODULE")
    prod_env.update(
        TEST_GENERATED_ROOT=str(project),
        SECRET_KEY="synthetic-hosted-test-key-ABCDEFGHIJKLMNOPQRSTUVWXYZ-0123456789",
        DEBUG="True",
        EMAIL_HOST="mail.example.test",
        DEFAULT_FROM_EMAIL="reset@example.test",
        APPFORGE_ACCOUNT_AUTH_ATTEMPTS="2",
    )
    code = """
import os, sys
dotenv.load_dotenv = dotenv.main.load_dotenv = lambda *args, **kwargs: False
sys.path.insert(0, os.environ['TEST_GENERATED_ROOT'])
from config.wsgi import application
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import Client, override_settings
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice
assert settings.SETTINGS_MODULE == 'config.production_settings'
assert not settings.DEBUG and settings.SESSION_COOKIE_SECURE and settings.CSRF_COOKIE_SECURE
assert settings.APPFORGE_PASSWORD_RESET_ENABLED
assert settings.MAILERS['default']['OPTIONS']['use_tls']
call_command('migrate', verbosity=0, interactive=False)
call_command('makemigrations', 'hosted_auth', check=True, dry_run=True, verbosity=0)
call_command('collectstatic', verbosity=0, interactive=False)
users = get_user_model().objects
admin = users.create_superuser('test-admin', password='synthetic-violet-ferry-48')
users.create_user('reader', 'reader@example.test', 'synthetic-violet-ferry-48')
device = TOTPDevice.objects.create(name='authenticator', user=admin)
client = Client(HTTP_HOST='app.example.test')
assert client.get('/accounts/login/').url.startswith('https://')
assert client.get('/accounts/login/', REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_PROTO='https').status_code == 200
assert client.get('/accounts/login/', REMOTE_ADDR='192.0.2.2', HTTP_X_FORWARDED_PROTO='https').status_code == 301
response = client.post('/accounts/login/', {'username': admin.username, 'password': 'synthetic-violet-ferry-48'}, secure=True)
assert response.status_code == 302
assert client.cookies[settings.SESSION_COOKIE_NAME]['secure']
assert client.cookies[settings.CSRF_COOKIE_NAME]['secure']
assert client.get('/', secure=True).url.startswith('/admin/login/?next=')
qr_url = f'/admin/otp_totp/totpdevice/{device.pk}/qrcode/'
assert client.get(qr_url, secure=True).url.startswith('/admin/login/?next=')
otp = str(totp(device.bin_key, step=device.step, t0=device.t0, digits=device.digits, drift=device.drift)).zfill(device.digits)
response = client.post('/admin/login/', {'username': admin.username, 'password': 'synthetic-violet-ferry-48',
                                         'otp_token': otp, 'otp_device': device.persistent_id},
                       secure=True, REMOTE_ADDR='203.0.113.12')
assert response.status_code == 302
assert client.get('/admin/', secure=True).status_code == 200
assert client.get('/', secure=True).status_code == 200
response = client.get(qr_url, secure=True)
assert response.status_code == 200 and response['Content-Type'] == 'image/svg+xml'
fresh = Client(HTTP_HOST='app.example.test')
assert fresh.post('/admin/login/', {'username': admin.username, 'password': 'wrong'}, secure=True,
                  REMOTE_ADDR='203.0.113.13').status_code == 429
with override_settings(APPFORGE_PASSWORD_RESET_ENABLED=False):
    assert b'Forgot password?' not in fresh.get('/accounts/login/', secure=True).content
    assert fresh.post('/accounts/password-reset/', {'email': 'reader@example.test'}, secure=True).status_code == 404
with override_settings(MAILERS={'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}):
    assert fresh.post('/accounts/password-reset/', {'email': 'reader@example.test'}, secure=True).status_code == 302
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ['reader@example.test']
    assert 'https://app.example.test/accounts/reset/' in mail.outbox[0].body
"""
    result = run_python(code, prod_env)
    assert result.returncode == 0, result.stderr
    prod_env["ALLOWED_HOSTS"] = "*"
    result = run_python(code, prod_env)
    assert "ALLOWED_HOSTS must contain explicit hostnames or IP addresses" in result.stderr


def test_development_profile_retains_default_paths_without_reading_dotenv(prod_env):
    for name in ('APPFORGE_PORTAL_DB', 'APPFORGE_ARTIFACT_ROOT', 'APPFORGE_TERMINAL_DB', 'DJANGO_SECRET_KEY'):
        prod_env.pop(name)
    code = """import dotenv
calls = []
dotenv.load_dotenv = lambda *args, **kwargs: calls.append(True)
import web.settings as s
assert calls == [True] and s.DEBUG and s.ALLOWED_HOSTS == ['*']
assert s.DATABASES['default']['NAME'] == s.BASE_DIR / 'data' / 'appforge_web.sqlite3'
assert s.MEDIA_ROOT == s.BASE_DIR / 'generated_output'
assert s.TERMINAL_SQL_DATABASE == s.BASE_DIR / 'data' / 'terminal_sql_demo.sqlite3'
"""
    result = run_python(code, prod_env)
    assert result.returncode == 0, result.stderr


def test_private_downloads_on_production_paths(prod_env):
    code = r'''
from pathlib import Path
import django
django.setup()
from django.conf import settings
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.test import Client
from web.models import GenerationRequest
call_command('migrate', verbosity=0, interactive=False)
root = Path(settings.MEDIA_ROOT); root.mkdir()
artifact = root / 'private.zip'; artifact.write_bytes(b'private')
User = get_user_model(); owner = User.objects.create_user(username='owner')
other = User.objects.create_user(username='other')
record = GenerationRequest.objects.create(owner=owner, client_ip='127.0.0.1', prompt='test', theme='forest', status='completed', zip_path=str(artifact))
c = Client(HTTP_HOST='app.example.test', secure=True)
assert c.get(f'/download/{record.pk}/zip/', secure=True).status_code == 302
c.force_login(other); assert c.get(f'/download/{record.pk}/zip/', secure=True).status_code == 404
c.force_login(owner); assert c.cookies[settings.SESSION_COOKIE_NAME]['secure']
response = c.get(f'/download/{record.pk}/zip/', secure=True)
assert response.status_code == 200 and b''.join(response.streaming_content) == b'private'
assert response['Cache-Control'] == 'private, no-store'
assert c.get('/media/private.zip', secure=True).status_code == 404
assert c.get('/static/private.zip', secure=True).status_code == 404
'''
    result = run_python(code, prod_env)
    assert result.returncode == 0, result.stderr
