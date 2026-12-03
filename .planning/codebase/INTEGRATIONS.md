# External Integrations

**Analysis Date:** 2026-10-11

## APIs & External Services

**LLM Provider (Groq Cloud API):**
- **Purpose**: Generates candidate app specs and patch operations during spec synthesis (Tiers 2 & 3). Never invoked at runtime by generated apps.
- **Client SDK**: `groq` Python library
- **Authentication**: `GROQ_API_KEY` loaded from `.env`
- **Model**: Controlled via `GROQ_MODEL` environment variable (e.g. `llama-3.1-70b-versatile`); never hard-coded
- **Rate Limit Handling**: Exponential backoff with jitter and sleep handling (`GROQ_SLEEP_SECONDS`, built-in 429 backoff)

## Data Storage

**Databases:**
- **Development / Default**: SQLite (`db.sqlite3`), embedded, zero-configuration
- **Production Target (Generated Apps)**: PostgreSQL on Render via `dj-database-url` / `DATABASE_URL` fallback to SQLite

**File & Dataset Storage:**
- **Blueprints**: Local JSON repository in `blueprints/` (25 domains validated)
- **Examples**: Fixed reference specs in `examples/` (`library.json`, `inventory.json`, `clinic.json`)
- **NLP Datasets**: JSON Lines in `data/` (`dataset.jsonl`, `train.jsonl`, `test.jsonl`, `stats.jsonl` - all git-ignored)
- **Trained Artifacts**: `models/domain_clf.joblib` and `models/ner_model/`
- **Generated Outputs**: `.zip` archives and PDFs in `generated_output/` (git-ignored)

## Authentication & Identity

**Generated Applications:**
- Django authentication subsystem (`django.contrib.auth`)
- Custom registration/signup view with group/role assignment
- Role-based access control (RBAC) powered by Django `Group` and view-level permission checks
- Session-based authentication using Django secure session cookies

## Hosting & Deployment Targets

**Render (Free Tier):**
- Configured via `Procfile` (`web: gunicorn config.wsgi:application`)
- WhiteNoise static asset serving

**PythonAnywhere (Free Tier):**
- Step-by-step instructions generated inside the deployment PDF (`generator/package.py`)
