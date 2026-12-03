# Codebase Concerns

**Analysis Date:** 2026-10-11

## Tech Debt & Fragile Areas

**1. Groq Cloud Rate Limits & Daily Quotas:**
- **Issue**: Groq free tier enforces strict Requests Per Minute (RPM), Tokens Per Minute (TPM), and daily quotas.
- **Impact**: Large batch dataset generation (`generator/make_dataset.py`) can encounter HTTP 429 or `DailyLimitError`.
- **Mitigation**: Exponential backoff with regex-based wait timing, configurable `GROQ_SLEEP_SECONDS` delay, and incremental appending to `data/dataset.jsonl` so progress is never lost on interruption.

**2. Model Dependency & Colab Handoff Gap:**
- **Issue**: Spec Engine requires trained artifacts (`models/domain_clf.joblib` and `models/ner_model/`), which are trained outside the local environment on Google Colab.
- **Impact**: Spec Engine must not crash if model files are absent.
- **Mitigation**: Architecture explicitly mandates a zero-dependency fallback: TF-IDF cosine similarity retrieval over blueprint aliases when joblib/spaCy models are missing.

**3. Windows PowerShell Environment Constraints:**
- **Issue**: Host system is Windows with PowerShell 5.1. Chaining syntax with `&&` fails in standard PowerShell.
- **Mitigation**: All agent and test commands must use semicolons `;` or multiline execution, using `venv\Scripts\...` directly.

**4. Generator Test Duration:**
- **Issue**: Running full pytest executes Django `makemigrations`, `migrate`, and spawned Django test suites in temp directories, taking ~4 minutes.
- **Mitigation**: Run focused suites (`test_spec.py`, `test_blueprints.py`, `test_audit_blueprints.py`) during iterative loops; run full `pytest` before commits.

## Security Considerations

**1. LLM Output Injection (Non-Negotiable Core Principle):**
- **Risk**: Malicious prompt injections attempting to inject arbitrary Python code or Django settings.
- **Mitigation**: AI output only ever becomes a validated `AppSpec` JSON object. Never code, never file paths, never template text. Pydantic models validate regexes on all entity and field names, and code generation strictly uses Jinja2 with `StrictUndefined` and `repr()` escaping.

**2. Path Traversal Sandbox Escaping:**
- **Risk**: User-controlled or generated app names attempting directory traversal (e.g., `../../etc`).
- **Mitigation**: `generator/generate.py` enforces strict path resolution and verifies `resolved.relative_to(base_dir)`.

**3. Information Disclosure & Secret Leakage:**
- **Risk**: Accidental bundling of local `.env`, SQLite databases with credentials, or cache files into user downloads.
- **Mitigation**: `generator/package.py` excludes `.env`, `db.sqlite3`, `staticfiles`, `venv`, and `__pycache__` with explicit unit test verification (`test_package.py`).
