# Architecture

**Analysis Date:** 2026-10-11

## Pattern Overview

**Overall Pattern:** Compiler/Synthesizer Architecture (Spec Engine + Jinja2 Template Scaffolder)

**Key Architectural Principles:**
1. **The LLM Never Writes Code:** Groq outputs validated JSON specifications (`AppSpec`) only. All Python, HTML, and configuration files are synthesized deterministically from trusted Jinja2 templates (`templates_src/`).
2. **Deterministic & Reproducible Generation:** Given the exact same validated `AppSpec`, `generator/generate.py` will produce bit-for-bit identical Django projects.
3. **Minimizing Remote LLM Calls:** A 3-tier routing architecture resolves as many prompts as possible from local blueprints with zero API calls.

## System Pipeline & Layers

```
User Prompt + Theme
         │
         ▼
┌──────────────────┐
│    Disk Cache    │  (Checks hashed prompt in .cache/)
└────────┬─────────┘
         │ (miss)
         ▼
┌────────────────────────┐
│   Domain Classifier    │  (TF-IDF + Logistic Regression, fallback to cosine TF-IDF)
└────────┬───────────────┘
         │
         ▼
┌────────────────────────┐
│     spaCy NER Model    │  (Extracts ENTITY, ROLE, FIELD; diffs against blueprint)
└────────┬───────────────┘
         │
         ▼
┌────────────────────────┐
│     Decision Logic     │
└────────┬───────────────┘
         ├── Tier 1 (prob ≥ HIGH & ≤1 uncovered concept): Direct Blueprint (0 Groq calls)
         ├── Tier 2 (prob ≥ LOW): Blueprint + Groq Patch Ops (1 Groq call)
         └── Tier 3 (prob < LOW): Groq Full Spec generation (1-3 attempts with error feedback)
         │
         ▼
┌────────────────────────┐
│ Validate & Auto-Repair │  (Pydantic validation + deterministic FK/role referential cleanup)
└────────┬───────────────┘
         │ Validated AppSpec
         ▼
┌────────────────────────┐
│   Jinja2 Generation    │  (Renders templates_src/, runs makemigrations in sandbox)
└────────┬───────────────┘
         │
         ▼
┌────────────────────────┐
│  Packaging & Delivery  │  (ReportLab PDF + ZIP archive via generator/package.py)
└────────────────────────┘
```

## Layers & Components

**1. Specification & Domain Layer (`generator/spec_schema.py`, `blueprints/`):**
- Strictly validates spec structure via Pydantic (`AppSpec`, `EntitySpec`, `FieldSpec`, `BlueprintWrapper`).
- Enforces PascalCase entities, snake_case fields/roles, allowed field types, choice options (2–8 items), and permission constraints.
- Houses 25 audited, domain-specific blueprint specs in `blueprints/<domain>.json`.

**2. Spec Engine & Routing Layer (`generator/engine.py`, `generator/nlp.py`, `generator/llm.py`):**
- `nlp.py`: Runs scikit-learn classifier (`models/domain_clf.joblib`) and spaCy NER (`models/ner_model/`).
- `llm.py`: Encapsulates Groq client calls, exponential backoff, JSON mode enforcement, and error feedback loops.
- `engine.py`: Orchestrates cache check, classification, NER diffing, decision routing, patch applying, and logging to `data/stats.jsonl`.

**3. Code Generation Layer (`generator/generate.py`, `templates_src/`):**
- Renders `.j2` templates (`models.py.j2`, `registry.py.j2`, `views.py.j2`, `forms.py.j2`, `urls.py.j2`).
- Copies static files and target theme CSS from `themes/<theme>.css` to `static/theme.css`.
- Enforces sandboxed output verification (`_resolve_and_check`) to prevent path traversal attacks.
- Executes `python manage.py makemigrations` in the generated workspace so output ships with ready-to-migrate schemas.

**4. Packaging Layer (`generator/package.py`):**
- `make_zip`: Bundles the project while filtering out secrets (`.env`, `db.sqlite3`), virtual environments, and caches.
- `make_pdf`: Compiles custom deployment manual (Render & PythonAnywhere steps) via ReportLab Platypus tables and styles.
- `build_package`: High-level entry point returning zip path, pdf path, and archive size.

**5. Presentation / Web Layer (`web/`, planned):**
- Django frontend allowing prompt input, theme selection, real-time generation progress, and artifact download.
- Preserves existing `/sql/` terminal assistant.
