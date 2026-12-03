"""
Django settings for the LibraryManager reference project.

All tuneable values are read from a .env file (python-dotenv).
The only env-file-dependent code lives here so templates can replace this
file wholesale.
"""
import os
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_database_url(url: str | None) -> dict:
    """
    Minimal DATABASE_URL parser — no extra packages required.
    Supports:
      sqlite:///relative/path.db
      sqlite:////absolute/path.db
      postgres://user:pass@host:port/dbname
      postgresql://user:pass@host:port/dbname
    """
    if not url:
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    if url.startswith("sqlite:///"):
        db_path = url[len("sqlite:///"):]
        # Four slashes → absolute path on Unix; three slashes → relative
        if url.startswith("sqlite:////"):
            db_path = "/" + url[len("sqlite:////"):]
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": db_path if os.path.isabs(db_path) else BASE_DIR / db_path,
        }
    if url.startswith(("postgres://", "postgresql://")):
        parsed = urlsplit(url)
        query = parse_qs(parsed.query)
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed.path.lstrip("/")),
            "USER": unquote(parsed.username or ""),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": parsed.hostname or "",
            "PORT": parsed.port or 5432,
            "OPTIONS": {key: values[-1] for key, values in query.items()},
        }
    raise ValueError("Unsupported DATABASE_URL scheme; use sqlite, postgres or postgresql.")


# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------
SECRET_KEY = os.environ.get("SECRET_KEY", "insecure-dev-key-change-me")
DEBUG = os.environ.get("DEBUG", "True").lower() in ("1", "true", "yes")
if not DEBUG and SECRET_KEY in {"", "insecure-dev-key-change-me", "change-me", "change-me-to-a-long-random-string"}:
    raise ImproperlyConfigured("Set a unique SECRET_KEY before running with DEBUG=False.")
ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if h.strip()
]

# ---------------------------------------------------------------------------
# Application definition
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    # Project apps
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# Record-bearing messages remain server-side and are cleared at logout.
MESSAGE_STORAGE = "core.message_storage.PrivateMessageStorage"
SESSION_ENGINE = "core.session_backend"

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                # Inject registry into every template
                "core.context_processors.registry_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
DATABASES = {
    "default": _parse_database_url(os.environ.get("DATABASE_URL")),
}

# ---------------------------------------------------------------------------
# Password validation
# ---------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

if "test" in sys.argv:
    PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ]

# ---------------------------------------------------------------------------
# Internationalisation
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

# Use plain StaticFilesStorage in DEBUG or test mode (no collectstatic needed).
# Use CompressedManifestStaticFilesStorage only in production.
_USE_MANIFEST_STORAGE = not DEBUG and "test" not in sys.argv
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedManifestStaticFilesStorage"
            if _USE_MANIFEST_STORAGE
            else "django.contrib.staticfiles.storage.StaticFilesStorage"
        ),
    },
}

# Silence whitenoise warning about missing staticfiles/ directory in dev/test
import warnings  # noqa: E402
warnings.filterwarnings(
    "ignore",
    message="No directory at:.*staticfiles",
    category=UserWarning,
)

# ---------------------------------------------------------------------------
# Auth redirects
# ---------------------------------------------------------------------------
LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/accounts/login/"

# ---------------------------------------------------------------------------
# Email – console backend (password-reset emails go to stdout)
# ---------------------------------------------------------------------------
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# ---------------------------------------------------------------------------
# Default primary key
# ---------------------------------------------------------------------------
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
