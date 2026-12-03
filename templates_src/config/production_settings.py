"""HTTPS settings for a hosted generated application."""
import ipaddress
import os
import re

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import validate_email

from .settings import *  # noqa: F403


def _integer(name, default, minimum=0, maximum=None):
    try:
        value = int(os.environ.get(name, default))
    except ValueError:
        raise ImproperlyConfigured(f"{name} must be an integer.") from None
    if value < minimum or (maximum is not None and value > maximum):
        raise ImproperlyConfigured(f"{name} is outside the supported range.")
    return value


def _items(name):
    return [part.strip() for part in os.environ.get(name, "").split(",") if part.strip()]


def _explicit_host(host):
    if host.startswith("[") and host.endswith("]"):
        try:
            return isinstance(ipaddress.ip_address(host[1:-1]), ipaddress.IPv6Address) and "%" not in host
        except ValueError:
            return False
    return bool(re.fullmatch(r"(?=.{1,253}$)[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*", host))


SECRET_KEY = os.environ.get("SECRET_KEY", "")
if (len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5 or SECRET_KEY.startswith("django-insecure-")
        or any(marker in SECRET_KEY.lower() for marker in ("changeme", "change-me", "replace-me", "placeholder", "development"))):
    raise ImproperlyConfigured("SECRET_KEY must be a strong non-development secret.")

DEBUG = False
ALLOWED_HOSTS = _items("ALLOWED_HOSTS")
if not ALLOWED_HOSTS or not all(_explicit_host(host) for host in ALLOWED_HOSTS):
    raise ImproperlyConfigured("ALLOWED_HOSTS must contain explicit hostnames or IP addresses.")

try:
    TRUSTED_PROXY_IPS = [str(ipaddress.ip_address(ip)) for ip in _items("APPFORGE_TRUSTED_PROXY_IPS")]
except ValueError:
    raise ImproperlyConfigured("APPFORGE_TRUSTED_PROXY_IPS must contain explicit IP addresses.") from None
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if TRUSTED_PROXY_IPS else None
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = _integer("APPFORGE_HSTS_SECONDS", 0)
STORAGES = {
    **STORAGES,
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

INSTALLED_APPS = [
    "config.hosted_auth.site_config.HostedAdminConfig",
    *[app for app in INSTALLED_APPS if app != "django.contrib.admin"],
    "config.hosted_auth",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
]
MIDDLEWARE = [
    "config.hosted_auth.proxy.TrustedProxyMiddleware",
    *MIDDLEWARE,
    "django_otp.middleware.OTPMiddleware",
    "config.hosted_auth.middleware.HostedLoginProtection",
]
APPFORGE_LOGIN_WINDOW_MODEL = "hosted_auth.LoginWindow"
APPFORGE_THROTTLED_LOGIN_VIEWS = ("login", "admin:login")
APPFORGE_LOGIN_ACCEPTS_EMAIL = False
APPFORGE_AUTH_ATTEMPTS = _integer("APPFORGE_AUTH_ATTEMPTS", 10)
APPFORGE_ACCOUNT_AUTH_ATTEMPTS = _integer("APPFORGE_ACCOUNT_AUTH_ATTEMPTS", 10)
APPFORGE_AUTH_WINDOW_SECONDS = _integer("APPFORGE_AUTH_WINDOW_SECONDS", 300, minimum=1)

_email_host = os.environ.get("EMAIL_HOST", "").strip()
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "").strip()
_email_user = os.environ.get("EMAIL_HOST_USER", "")
_email_password = os.environ.get("EMAIL_HOST_PASSWORD", "")
APPFORGE_PASSWORD_RESET_ENABLED = bool(
    _email_host and DEFAULT_FROM_EMAIL and bool(_email_user) == bool(_email_password)
)
if APPFORGE_PASSWORD_RESET_ENABLED:
    try:
        validate_email(DEFAULT_FROM_EMAIL)
    except ValidationError:
        raise ImproperlyConfigured("DEFAULT_FROM_EMAIL must be a valid email address.") from None
# The development profile uses the legacy console backend setting.
del EMAIL_BACKEND
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": _email_host,
            "port": _integer("EMAIL_PORT", 587, minimum=1, maximum=65535),
            "username": _email_user,
            "password": _email_password,
            "use_tls": True,
            "timeout": 10,
        },
    },
}
