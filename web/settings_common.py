"""
Django settings for AppForge Web application.
"""

from __future__ import annotations

import os
from pathlib import Path
from web.database_config import portal_database
BASE_DIR = Path(__file__).resolve().parent.parent

_DEVELOPMENT_SECRET_KEY = "appforge-dev-secret-key-3b4f62ac983ef11"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", _DEVELOPMENT_SECRET_KEY)
DEBUG = os.environ.get("DEBUG", "True").lower() in ("true", "1", "yes")

ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "web",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "web.urls"
CSRF_FAILURE_VIEW = "web.errors.csrf_failure"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "web" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "web.wsgi.application"

DATABASES = {"default": portal_database(os.environ, os.environ.get("APPFORGE_PORTAL_DB") or BASE_DIR / "data" / "appforge_web.sqlite3")}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [
    d for d in [BASE_DIR / "themes", BASE_DIR / "web" / "static"]
    if d.exists()
]

MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("APPFORGE_ARTIFACT_ROOT") or BASE_DIR / "generated_output")
APPFORGE_WINDOWS_BUILD_PYTHON = os.environ.get("APPFORGE_WINDOWS_BUILD_PYTHON", "")
APPFORGE_WINDOWS_SIGNTOOL = os.environ.get("APPFORGE_WINDOWS_SIGNTOOL", "")
APPFORGE_WINDOWS_SIGNER_THUMBPRINT = os.environ.get("APPFORGE_WINDOWS_SIGNER_THUMBPRINT", "")
APPFORGE_WINDOWS_TIMESTAMP_URL = os.environ.get("APPFORGE_WINDOWS_TIMESTAMP_URL", "")
TERMINAL_SQL_DATABASE = Path(os.environ.get("APPFORGE_TERMINAL_DB") or BASE_DIR / "data" / "terminal_sql_demo.sqlite3")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "landing"

AUTHENTICATION_BACKENDS = ['web.auth.PortalEmailBackend', 'django.contrib.auth.backends.ModelBackend', 'allauth.account.auth_backends.AuthenticationBackend']
SOCIALACCOUNT_ADAPTER = 'web.social_auth.PortalSocialAccountAdapter'
SOCIALACCOUNT_EMAIL_AUTHENTICATION = False
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = False
SOCIALACCOUNT_STORE_TOKENS = False
SOCIALACCOUNT_EMAIL_VERIFICATION = 'none'
SOCIALACCOUNT_LOGIN_ON_GET = False
ACCOUNT_EMAIL_VERIFICATION = 'none'
SOCIALACCOUNT_PROVIDERS = {'google': {'SCOPE': ['openid', 'email', 'profile'], 'OAUTH_PKCE_ENABLED': True}}
if os.environ.get('GOOGLE_OAUTH_CLIENT_ID') and os.environ.get('GOOGLE_OAUTH_CLIENT_SECRET'):
    SOCIALACCOUNT_PROVIDERS['google']['APP'] = {'client_id': os.environ['GOOGLE_OAUTH_CLIENT_ID'], 'secret': os.environ['GOOGLE_OAUTH_CLIENT_SECRET']}
GOOGLE_SIGNIN_ENABLED = bool(os.environ.get('GOOGLE_OAUTH_CLIENT_ID') and os.environ.get('GOOGLE_OAUTH_CLIENT_SECRET'))
APPFORGE_EMAIL_BACKEND = os.environ.get('APPFORGE_EMAIL_BACKEND', 'smtp').strip().lower()
if APPFORGE_EMAIL_BACKEND == 'gmail':
    MAILERS = {'default': {'BACKEND': 'web.email_backends.GmailEmailBackend', 'OPTIONS': {
        'credentials_file': os.environ.get('APPFORGE_GMAIL_CREDENTIALS_FILE', ''), 'timeout': 10,
    }}}
elif APPFORGE_EMAIL_BACKEND == 'brevo':
    MAILERS = {'default': {'BACKEND': 'web.email_backends.BrevoEmailBackend', 'OPTIONS': {
        'api_key': os.environ.get('APPFORGE_BREVO_API_KEY', ''), 'timeout': 10,
    }}}
elif APPFORGE_EMAIL_BACKEND == 'smtp':
    MAILERS = {'default': {'BACKEND': 'django.core.mail.backends.smtp.EmailBackend', 'OPTIONS': {
        'host': os.environ.get('APPFORGE_EMAIL_HOST', 'localhost'),
        'port': int(os.environ.get('APPFORGE_EMAIL_PORT', '587')),
        'username': os.environ.get('APPFORGE_EMAIL_USER', ''),
        'password': os.environ.get('APPFORGE_EMAIL_PASSWORD', ''),
        'use_tls': True, 'timeout': 10,
    }}}
else:
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured('APPFORGE_EMAIL_BACKEND must be smtp, brevo, or gmail')
DEFAULT_FROM_EMAIL = os.environ.get('APPFORGE_FROM_EMAIL', '')
APPFORGE_PUBLIC_URL = os.environ.get('APPFORGE_PUBLIC_URL', '')

# AppForge Specific Settings
APPFORGE_DAILY_GENERATION_LIMIT = int(os.environ.get("APPFORGE_DAILY_LIMIT", "5"))
APPFORGE_IP_DAILY_LIMIT = int(os.environ.get("APPFORGE_IP_DAILY_LIMIT", "5"))
APPFORGE_MAX_ACCOUNT_JOBS = int(os.environ.get("APPFORGE_MAX_ACCOUNT_JOBS", "3"))
APPFORGE_MAX_QUEUED_JOBS = int(os.environ.get("APPFORGE_MAX_QUEUED_JOBS", "50"))
APPFORGE_MAX_RUNNING_JOBS = int(os.environ.get("APPFORGE_MAX_RUNNING_JOBS", "2"))
APPFORGE_PROMPT_NORMALIZATION = os.environ.get('APPFORGE_PROMPT_NORMALIZATION', 'disabled')
APPFORGE_SPEECH_ADAPTER = os.environ.get('APPFORGE_SPEECH_ADAPTER', 'browser')
APPFORGE_AUTH_ATTEMPTS = int(os.environ.get("APPFORGE_AUTH_ATTEMPTS", "10"))
APPFORGE_ACCOUNT_AUTH_ATTEMPTS = int(os.environ.get("APPFORGE_ACCOUNT_AUTH_ATTEMPTS", "10"))
APPFORGE_AUTH_WINDOW_SECONDS = max(1, int(os.environ.get("APPFORGE_AUTH_WINDOW_SECONDS", "300")))
APPFORGE_TERMINAL_MAX_ACTIVE = int(os.environ.get("APPFORGE_TERMINAL_MAX_ACTIVE", "2"))
APPFORGE_TERMINAL_USER_HOURLY_LIMIT = int(os.environ.get("APPFORGE_TERMINAL_USER_HOURLY_LIMIT", "20"))
APPFORGE_TERMINAL_DAILY_LIMIT = int(os.environ.get("APPFORGE_TERMINAL_DAILY_LIMIT", "200"))
APPFORGE_ARTIFACT_RETENTION_DAYS = int(os.environ.get("APPFORGE_ARTIFACT_RETENTION_DAYS", "30"))
APPFORGE_DRAFT_RETENTION_DAYS = int(os.environ.get("APPFORGE_DRAFT_RETENTION_DAYS", "90"))
APPFORGE_SPEC_FILE_RETENTION_DAYS = int(os.environ.get("APPFORGE_SPEC_FILE_RETENTION_DAYS", "90"))
APPFORGE_BACKUP_RETENTION_DAYS = int(os.environ.get("APPFORGE_BACKUP_RETENTION_DAYS", "90"))
APPFORGE_METRICS_RETENTION_DAYS = int(os.environ.get("APPFORGE_METRICS_RETENTION_DAYS", "30"))
