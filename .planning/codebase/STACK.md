# Technology Stack

**Analysis Date:** 2026-10-11

## Languages

**Primary:**
- Python 3.12.9 — core application logic, spec validation, code generator, packaging, CLI, testing, and ML pipelines (`generator/`, `base_app/`, `tests/`, `scripts/`)

**Secondary:**
- HTML/CSS — Jinja2 template sources (`templates_src/`) and theme stylesheets (`themes/`)
- Markdown — architectural guidelines and specifications (`docs/`, `AGENTS.md`)

## Runtime

**Environment:**
- Python 3.12 virtual environment located at `venv/` (activated via `venv\Scripts\Activate.ps1`)
- OS: Windows (PowerShell 5 CLI environment, chaining with `;` or multiline, no `&&`)

**Package Manager:**
- pip (standard Python package management via `requirements.txt`)

## Frameworks

**Core:**
- Django 6.1 — framework for `base_app/` (hand-built reference) and planned `web/` UI
- Pydantic 2 — strict data modeling and validation (`generator/spec_schema.py`)
- Jinja2 3.1 — template rendering engine producing generated Django projects (`generator/generate.py`)
- ReportLab — programmatic PDF generation for hosting instructions (`generator/package.py`)

**Testing:**
- pytest 9.1 — test runner with configuration in `pytest.ini` (`pythonpath = .`, `testpaths = tests`)

**NLP / ML & External Services:**
- Groq Python SDK — fast inference API for blueprint/spec drafting and patch operations
- scikit-learn — TF-IDF vectorizer + Logistic Regression domain classifier (`models/domain_clf.joblib`)
- spaCy — entity recognition model for concept extraction (`models/ner_model/`)
- joblib — model persistence and deserialization

## Key Dependencies

**Critical:**
- `pydantic`: Enforces schema integrity, boundary checks, identifier naming rules, and spec auto-repair
- `jinja2`: Renders Django views, models, URLs, settings, and templates strictly from validated specs
- `groq`: Remote LLM client for Tier 2 (patch) and Tier 3 (full spec synthesis)
- `reportlab`: Builds deployment PDFs for Render and PythonAnywhere
- `scikit-learn` & `spacy`: Powers the offline/local 3-tier Spec Engine classifier and concept parser
- `whitenoise`: Static asset handling for generated apps and web portal
- `python-dotenv`: Environment variable loader for Groq API keys and threshold settings

## Configuration

**Environment Configuration:**
- `.env` (git-ignored, secrets and API credentials)
- `.env.example` (specifies `GROQ_API_KEY`, `GROQ_MODEL`, `HIGH_THRESHOLD`, `LOW_THRESHOLD`)

**Project Configuration:**
- `pytest.ini` — sets root pythonpath and test discovery
- `Procfile` — deployment entry point for Render/PythonAnywhere
