"""Fail-closed settings for a single-host HTTPS deployment."""
import ipaddress
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

from web.settings_common import *  # noqa: F403
from web.settings_common import _DEVELOPMENT_SECRET_KEY


def _csv(name):
    return [part.strip() for part in os.environ.get(name, "").split(",") if part.strip()]


def _valid_host(value):
    if value.startswith("[") != value.endswith("]"):
        return False
    host = value[1:-1] if value.startswith("[") else value
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return bool(re.fullmatch(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*", host))


def _absolute_path(name):
    value = os.environ.get(name, "").strip()
    path = Path(value).expanduser()
    if not value or not path.is_absolute():
        raise ImproperlyConfigured(f"{name} must be an absolute path")
    return path.resolve()


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if (len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5
        or SECRET_KEY == _DEVELOPMENT_SECRET_KEY or SECRET_KEY.startswith("django-insecure-")
        or any(marker in SECRET_KEY.lower() for marker in ("changeme", "change-me", "replace-me", "placeholder", "development"))):
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be a strong non-development secret")

DEBUG = False
ALLOWED_HOSTS = _csv("ALLOWED_HOSTS")
if (not ALLOWED_HOSTS or not all(_valid_host(host) for host in ALLOWED_HOSTS)
        or any(':' in host and not (host.startswith('[') and host.endswith(']')) for host in ALLOWED_HOSTS)):
    raise ImproperlyConfigured("ALLOWED_HOSTS must contain explicit hostnames or IP addresses")

CSRF_TRUSTED_ORIGINS = _csv("CSRF_TRUSTED_ORIGINS")
for origin in CSRF_TRUSTED_ORIGINS:
    try:
        parsed = urlsplit(origin)
        valid = (parsed.scheme == "https" and parsed.hostname and _valid_host(parsed.hostname)
                 and parsed.username is None and parsed.password is None and not parsed.path
                 and not parsed.query and not parsed.fragment and (parsed.port is None or 1 <= parsed.port <= 65535))
    except ValueError:
        valid = False
    if not valid:
        raise ImproperlyConfigured("CSRF_TRUSTED_ORIGINS must contain explicit HTTPS origins")

if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": _absolute_path("APPFORGE_PORTAL_DB")}}
MEDIA_ROOT = _absolute_path("APPFORGE_ARTIFACT_ROOT")
TERMINAL_SQL_DATABASE = _absolute_path("APPFORGE_TERMINAL_DB")
_portal_sqlite = DATABASES["default"]["NAME"] if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3" else None
_database_paths = [TERMINAL_SQL_DATABASE, *([_portal_sqlite] if _portal_sqlite else [])]
if any(db.is_dir() for db in _database_paths):
    raise ImproperlyConfigured("Database paths must refer to files")
if MEDIA_ROOT.exists() and not MEDIA_ROOT.is_dir():
    raise ImproperlyConfigured("APPFORGE_ARTIFACT_ROOT must be a directory")
if _portal_sqlite and _portal_sqlite == TERMINAL_SQL_DATABASE:
    raise ImproperlyConfigured("Portal and Terminal.SQL databases must be separate")
if _portal_sqlite and _portal_sqlite.exists() and TERMINAL_SQL_DATABASE.exists():
    if os.path.samefile(_portal_sqlite, TERMINAL_SQL_DATABASE):
        raise ImproperlyConfigured("Portal and Terminal.SQL databases must be separate")
if os.environ.get("APPFORGE_STATIC_ROOT", "").strip():
    STATIC_ROOT = _absolute_path("APPFORGE_STATIC_ROOT")

for static_path in [Path(STATIC_ROOT).resolve(), *(Path(p).resolve() for p in STATICFILES_DIRS)]:
    if MEDIA_ROOT.is_relative_to(static_path) or static_path.is_relative_to(MEDIA_ROOT):
        raise ImproperlyConfigured("Private artifacts must not overlap static paths")
    if any(db.is_relative_to(static_path) for db in _database_paths):
        raise ImproperlyConfigured("Database files must not be located under static paths")

TRUSTED_PROXY_IPS = []
for value in _csv("APPFORGE_TRUSTED_PROXY_IPS"):
    try:
        TRUSTED_PROXY_IPS.append(str(ipaddress.ip_address(value)))
    except ValueError as exc:
        raise ImproperlyConfigured("APPFORGE_TRUSTED_PROXY_IPS must contain explicit IP addresses") from exc
MIDDLEWARE = ["web.proxy.TrustedProxyMiddleware", *MIDDLEWARE]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if TRUSTED_PROXY_IPS else None
USE_X_FORWARDED_HOST = False
USE_X_FORWARDED_PORT = False
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
INSTALLED_APPS = [
    "templates_src.config.hosted_auth.site_config.HostedAdminConfig",
    *[app for app in INSTALLED_APPS if app != "django.contrib.admin"],
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
]
MIDDLEWARE = [
    *MIDDLEWARE,
    "django_otp.middleware.OTPMiddleware",
    "templates_src.config.hosted_auth.middleware.HostedLoginProtection",
]
APPFORGE_LOGIN_WINDOW_MODEL = "web.AuthenticationWindow"
APPFORGE_THROTTLED_LOGIN_VIEWS = ("admin:login",)
APPFORGE_LOGIN_ACCEPTS_EMAIL = True
APPFORGE_PASSWORD_RESET_ENABLED = bool(DEFAULT_FROM_EMAIL and {
    "smtp": os.environ.get("APPFORGE_EMAIL_HOST", "").strip(),
    "gmail": MAILERS["default"]["OPTIONS"].get("credentials_file"),
    "brevo": MAILERS["default"]["OPTIONS"].get("api_key"),
}[APPFORGE_EMAIL_BACKEND])
try:
    SECURE_HSTS_SECONDS = int(os.environ.get("APPFORGE_HSTS_SECONDS", "0"))
    if SECURE_HSTS_SECONDS < 0:
        raise ValueError
except ValueError as exc:
    raise ImproperlyConfigured("APPFORGE_HSTS_SECONDS must be a nonnegative integer") from exc
