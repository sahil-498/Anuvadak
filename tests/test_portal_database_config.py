from pathlib import Path
import subprocess
import sys

import pytest
from django.core.exceptions import ImproperlyConfigured

from web.database_config import portal_database


def test_sqlite_remains_default(tmp_path):
    assert portal_database({}, tmp_path / 'portal.sqlite3') == {
        'ENGINE': 'django.db.backends.sqlite3', 'NAME': tmp_path / 'portal.sqlite3'}


def test_postgres_requires_verified_tls_and_private_schema(tmp_path):
    cert = tmp_path / 'ca.pem'
    cert.write_text('test-only certificate placeholder')
    values = {'APPFORGE_POSTGRES_HOST': 'db.example.test', 'APPFORGE_POSTGRES_DB': 'portal',
              'APPFORGE_POSTGRES_USER': 'portal_user', 'APPFORGE_POSTGRES_PASSWORD': 'test-password',
              'APPFORGE_POSTGRES_SCHEMA': 'appforge_portal', 'APPFORGE_POSTGRES_SSLROOTCERT': str(cert)}
    config = portal_database(values, Path('unused'))
    assert config['ENGINE'] == 'django.db.backends.postgresql'
    assert config['OPTIONS'] == {'sslmode': 'verify-full', 'sslrootcert': str(cert),
                                 'prepare_threshold': None, 'options': '-c search_path=appforge_portal'}
    assert config['CONN_MAX_AGE'] == 0
    for key, value in [('APPFORGE_POSTGRES_PASSWORD', ''), ('APPFORGE_POSTGRES_SCHEMA', 'public'),
                       ('APPFORGE_POSTGRES_SCHEMA', 'x;DROP SCHEMA public'),
                       ('APPFORGE_POSTGRES_SSLROOTCERT', 'relative.pem'), ('APPFORGE_POSTGRES_PORT', '0')]:
        with pytest.raises(ImproperlyConfigured) as error:
            portal_database({**values, key: value}, Path('unused'))
        assert 'test-password' not in str(error.value)


def test_partial_postgres_configuration_does_not_fall_back_to_sqlite():
    with pytest.raises(ImproperlyConfigured):
        portal_database({'APPFORGE_POSTGRES_DB': 'portal'}, Path('unused'))


def test_postgres_integration_runner_refuses_without_disposable_confirmation():
    runner = Path(__file__).with_name('postgres_portal_checks.py')
    environment = {'SystemRoot': r'C:\Windows'} if sys.platform == 'win32' else {}
    result = subprocess.run([sys.executable, str(runner)], env=environment, text=True, capture_output=True)
    assert result.returncode != 0
    assert 'Refusing:' in result.stderr
