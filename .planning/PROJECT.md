# AppForge

## What This Is

AppForge is a Django-based developer scaffolding platform where users choose a design theme and describe a CRUD management application in natural English. AppForge synthesizes a downloadable, production-ready Django web project packaged in a `.zip` archive alongside a deployment PDF containing hosting steps for Render and PythonAnywhere free tiers.

## Core Value

**The LLM never writes code.** A Spec Engine converts user requests into a strictly validated JSON specification (`AppSpec`), and trusted Jinja2 templates generate all executable Django code, guaranteeing safety and determinism.

## Requirements

### Validated (Steps 0–7A Shipped)

- [x] **Step 0: Setup** — Python 3.12 environment, virtualenv, dependency tree, git repository.
- [x] **Step 1: Documentation** — Architecture, pipeline specifications, spec format schemas.
- [x] **Step 2: Spec Schema** — Pydantic models with strict boundaries, limits, and regexes (`generator/spec_schema.py`, 72 tests).
- [x] **Step 3: Base App** — Reference hand-built Django CRUD project for the Library domain (`base_app/`).
- [x] **Step 4: Jinja2 Generator** — Code synthesis from `templates_src/`, makemigrations generation, passing tests on library, inventory, and clinic (`generator/generate.py`).
- [x] **Step 5: Themes** — 5 design themes (`midnight`, `light-clean`, `brutalist`, `ocean`, `forest`) adhering to 11 CSS root variables (`themes/`).
- [x] **Step 6: Packaging** — ZIP compression filtering secrets and ReportLab PDF compilation (`generator/package.py`).
- [x] **Step 7A: Blueprint Library** — 25 domain blueprints compiled, audited, and validated with zero orphans and strict FK consistency (`blueprints/`).

### Active (Remaining Roadmap)

- [ ] **Phase 7B: Dataset Generation** — Generate synthetic user prompts and validated specs to assemble `data/dataset.jsonl`, split into `train.jsonl` and `test.jsonl`.
- [ ] **Phase 7C: Colab Training Handoff** — Define inputs and outputs for Google Colab training of domain classifier (`domain_clf.joblib`) and NER model (`ner_model/`).
- [ ] **Phase 7D: Spec Engine** — Implement 3-tier router (`engine.py`), NLP models/fallback wrapper (`nlp.py`), and Groq client (`llm.py`) with auto-repair and stats logging.
- [ ] **Phase 7E: Evaluation** — Benchmark Groq-only vs TF-IDF vs full Spec Engine across validity rate, zero-Groq share, and token usage (`scripts/evaluate.py`).
- [ ] **Phase 8: Web UI** — Build the AppForge web interface in `web/` with prompt input, theme selection, generation status, and archive downloads (preserving `/sql/`).
- [ ] **Phase 9: Candidate Review Loop** — Build `scripts/review_candidates.py` to triage `blueprints/candidates/`, promote valid specs, and log statistics.
- [ ] **Phase 10: Security Review & Report** — Conduct final audit against security rules, enforce per-user rate limiting, and author project submission report.

### Out of Scope

- Complex business logic, asynchronous worker queues, or arbitrary workflows beyond CRUD management apps.
- Single Page Applications (React, Vue) or Django REST Framework.
- Offline or local LLM execution (Groq Cloud is the single external API).
- LLMs generating executable code or modifying template sources.

## Context

- Primary runtime: Python 3.12 on Windows (PowerShell 5).
- LLM Provider: Groq API (`llama-3.1-70b-versatile` or configured model).
- Local Models: TF-IDF + Logistic Regression (domain classifier) and spaCy NER.
- Target Hosting: Render (PostgreSQL / SQLite via WhiteNoise) and PythonAnywhere.

## Constraints

- **Security Constraint**: AI output only ever becomes validated data; never code, never template source, never file paths.
- **Dependency Constraint**: No new dependencies without explicit declaration in `requirements.txt`.
- **Integrity Constraint**: `AGENTS.md`, `CLAUDE.md`, and `GEMINI.md` must be kept identical.
- **Reference Immutability**: `base_app/` and `docs/` must remain read-only unless specifically instructed.

## Key Decisions

| Decision | Rationale | Impact |
|---|---|---|
| The LLM never writes code | Eliminates hallucinations and injection vulnerabilities in generated software | Jinja2 templates are the single source of code |
| 3-Tier Spec Engine routing | Minimizes external Groq API reliance and operational cost | Over 50% of requests served with 0 Groq calls |
| Pydantic + deterministic repair | Rejects invalid specs and repairs trivial FK/role inconsistencies | Valid-spec rate target ≥ 95% |
| Self-contained migrations | Generated apps include their own migrations | Users can immediately deploy with `python manage.py migrate` |
