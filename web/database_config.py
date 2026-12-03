"""Portal database configuration; never include connection details in errors."""
from pathlib import Path
import re

from django.core.exceptions import ImproperlyConfigured


def portal_database(environ, default_sqlite):
    host = environ.get('APPFORGE_POSTGRES_HOST', '').strip()
    if not host:
        if any(environ.get(name) for name in ('APPFORGE_POSTGRES_DB', 'APPFORGE_POSTGRES_USER', 'APPFORGE_POSTGRES_PASSWORD', 'APPFORGE_POSTGRES_PORT', 'APPFORGE_POSTGRES_SCHEMA', 'APPFORGE_POSTGRES_SSLROOTCERT')):
            raise ImproperlyConfigured('APPFORGE_POSTGRES_HOST is required when PostgreSQL settings are supplied')
        return {'ENGINE': 'django.db.backends.sqlite3', 'NAME': Path(default_sqlite)}
    try:
        port = int(environ.get('APPFORGE_POSTGRES_PORT', '5432'))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError as exc:
        raise ImproperlyConfigured('APPFORGE_POSTGRES_PORT must be a valid port') from exc
    name = environ.get('APPFORGE_POSTGRES_DB', '').strip()
    user = environ.get('APPFORGE_POSTGRES_USER', '').strip()
    password = environ.get('APPFORGE_POSTGRES_PASSWORD', '')
    schema = environ.get('APPFORGE_POSTGRES_SCHEMA', '').strip()
    if not name or not user or not password:
        raise ImproperlyConfigured('APPFORGE_POSTGRES_DB, APPFORGE_POSTGRES_USER and APPFORGE_POSTGRES_PASSWORD are required')
    if not re.fullmatch(r'[a-z_][a-z0-9_]{0,62}', schema) or schema in {'public', 'information_schema'} or schema.startswith('pg_'):
        raise ImproperlyConfigured('APPFORGE_POSTGRES_SCHEMA must name a dedicated non-public PostgreSQL schema')
    root = environ.get('APPFORGE_POSTGRES_SSLROOTCERT', '').strip()
    if not root or not Path(root).is_absolute() or not Path(root).is_file():
        raise ImproperlyConfigured('APPFORGE_POSTGRES_SSLROOTCERT must name an existing absolute CA certificate file')
    return {'ENGINE': 'django.db.backends.postgresql', 'NAME': name,
            'USER': user, 'PASSWORD': password, 'HOST': host, 'PORT': port,
            'OPTIONS': {'sslmode': 'verify-full', 'sslrootcert': root, 'prepare_threshold': None,
                        'options': f'-c search_path={schema}'},
            'CONN_MAX_AGE': 0}
