# Roadmap: AppForge

## Overview

AppForge generates production-ready, downloadable Django CRUD web applications and deployment instruction PDFs from natural English prompts and chosen CSS themes. Core pipeline: prompt → disk cache → domain classifier → spaCy NER → 3-tier routing decision → Pydantic validation & auto-repair → Jinja2 template rendering → ZIP & PDF packaging. Steps 0 through 7A establish the foundation (spec schema, base app, Jinja2 generator, themes, packager, and 25 audited blueprints). The remaining roadmap delivers dataset generation, Colab training handoff, the 3-tier Spec Engine, pipeline evaluation, the web UI, candidate review loops, and security review.

## Phases

### Completed Foundations (Steps 0–7A)

- [x] **Step 0: Setup** — Project structure, Python 3.12 venv, dependencies, git tracking.
- [x] **Step 1: Documentation** — `docs/PLAN.md`, `docs/ARCHITECTURE.md`, `docs/SPEC_FORMAT.md`.
- [x] **Step 2: Spec Schema** — Pydantic models in `generator/spec_schema.py` (72 tests passing).
- [x] **Step 3: Base App** — Read-only reference Django CRUD project in `base_app/`.
- [x] **Step 4: Jinja2 Generator** — Code synthesis engine in `generator/generate.py` from `templates_src/`.
- [x] **Step 5: Themes** — 5 design themes in `themes/` with CSS variable contracts.
- [x] **Step 6: Packaging** — ZIP compression filtering secrets and ReportLab PDF instructions in `generator/package.py`.
- [x] **Step 7A: Blueprint Library** — 25 domain blueprints in `blueprints/` audited and validated (88 tests passing).

---

### Remaining Planned Phases

- [ ] **Phase 7B: Dataset Generation** — Generate synthetic user requests across domains and styles to create `data/dataset.jsonl`, then split into `train.jsonl` and `test.jsonl`.
- [ ] **Phase 7C: Colab Training Handoff** — Define precise input datasets and expected artifact schemas for training the domain classifier and spaCy NER model in Google Colab.
- [ ] **Phase 7D: Spec Engine (`engine.py`, `nlp.py`, `llm.py`)** — Implement the 3-tier decision engine, ML wrappers with TF-IDF fallback, Groq client with retry/backoff, and deterministic auto-repair.
- [ ] **Phase 7E: Evaluation** — Benchmark Groq-only vs TF-IDF vs full Spec Engine on valid-spec rate, zero-Groq rate, and token usage via `scripts/evaluate.py`.
- [ ] **Phase 8: Web UI** — Construct the AppForge Django web application in `web/` with interactive generator form, download flow, and preserved `/sql/` terminal assistant.
- [ ] **Phase 9: Candidate Review Loop** — Build `scripts/review_candidates.py` to triage Groq Tier 3 generated candidate specs, promote accepted ones to blueprints, and trigger retrain workflows.
- [ ] **Phase 10: Security Review & Report** — Conduct comprehensive security audit against ARCHITECTURE §Security Rules, enforce per-user rate limits, and author the final project submission report.

---

## Phase Details

### Phase 7B: Dataset Generation
**Goal**: Assemble a diverse, validated dataset of natural language prompts mapped to domain labels and validated `AppSpec` JSON objects, then split into training and test sets.
**Depends on**: Step 7A (25 blueprints in `blueprints/`)
**Key Files**: `generator/make_dataset.py`, `generator/split_dataset.py`, `tests/test_make_dataset.py`
**Outputs**: `data/dataset.jsonl`, `data/train.jsonl`, `data/test.jsonl`
**Success Criteria**:
  1. `generator/make_dataset.py` generates diverse prompts (one-liner, vague, detailed, casual/typo, role-specific) paired with validated specs across all 25 domains.
  2. Rate limit and daily quota handling pauses and resumes cleanly without data corruption.
  3. `generator/split_dataset.py` produces stratified `data/train.jsonl` and `data/test.jsonl` (~100 test samples across domains).
  4. All unit tests in `tests/test_make_dataset.py` pass.

### Phase 7C: Colab Training Handoff
**Goal**: Package inputs and define clear interface contracts/notebook instructions for offline Google Colab training of the domain classifier and spaCy NER model.
**Depends on**: Phase 7B
**Key Files**: `data/train.jsonl`, `data/test.jsonl`, Colab training notebook / script specification
**Inputs**: `data/train.jsonl`, `data/test.jsonl`, blueprint aliases from `blueprints/*.json`
**Outputs**:
  - `models/domain_clf.joblib` — TF-IDF vectorizer + Logistic Regression classifier predicting domain slug from prompt.
  - `models/ner_model/` — spaCy NER model pipeline tagging `ENTITY`, `ROLE`, and `FIELD` entities.
  - Baseline metrics recorded to `data/stats.jsonl` (accuracy, NER F1-score).
**Success Criteria**:
  1. Input data format is verified and ready for upload to Colab.
  2. Output directory `models/` and model loading contracts are explicitly defined and documented.
  3. User can execute the Colab notebook independently and place the resulting artifacts in `models/`.

### Phase 7D: Spec Engine (`engine.py`, `nlp.py`, `llm.py`)
**Goal**: Wire the full 3-tier Spec Engine pipeline that routes incoming user prompts to direct blueprint, blueprint+patch, or full Groq synthesis with deterministic auto-repair.
**Depends on**: Phase 7C (models defined; runs with TF-IDF fallback if models absent)
**Key Files**: `generator/nlp.py`, `generator/llm.py`, `generator/engine.py`, `tests/test_engine.py`
**Success Criteria**:
  1. `generator/nlp.py` wraps `domain_clf.joblib` and `ner_model/` with seamless fallback to TF-IDF cosine similarity over blueprint aliases if model files are missing.
  2. `generator/llm.py` provides Groq API client with JSON mode, exponential backoff, and validation feedback retries.
  3. `generator/engine.py` implements the 3 tiers (Tier 1: prob ≥ HIGH & ≤1 uncovered concept; Tier 2: prob ≥ LOW with patch ops; Tier 3: prob < LOW with candidate saving).
  4. Auto-repair cleans up dangling foreign keys and unmapped role permissions deterministically.
  5. Disk caching (`.cache/`) avoids redundant processing, and every request logs outcome and token usage to `data/stats.jsonl`.
  6. Unit and integration tests for engine, routing, and auto-repair pass with 100% mocked Groq calls.

### Phase 7E: Evaluation
**Goal**: Benchmark the pipeline across configurations (Groq-only vs TF-IDF baseline vs full Spec Engine) to validate the core project hypotheses.
**Depends on**: Phase 7D
**Key Files**: `scripts/evaluate.py`, `data/test.jsonl`
**Success Criteria**:
  1. `scripts/evaluate.py` runs test set prompts through all three pipeline modes.
  2. Valid-spec rate meets or exceeds the target (≥ 95%).
  3. Zero-Groq rate meets or exceeds the target (≥ 50% served via Tier 1 blueprint).
  4. Token consumption metrics demonstrate dramatic reduction in average Groq tokens per request.
  5. Detailed comparative benchmark table printed and saved to `data/stats.jsonl`.

### Phase 8: Web UI
**Goal**: Provide an intuitive web application interface for AppForge in `web/` allowing users to input prompts, select themes, watch generation, and download completed project archives.
**Depends on**: Phase 7D (Spec Engine ready)
**Key Files**: `web/` Django application, views, forms, templates, static assets
**Success Criteria**:
  1. Web interface allows entering prompt and selecting from 5 themes with live CSS theme preview.
  2. Generation pipeline executes synchronously or with progress feedback, serving the `.zip` archive and PDF instructions.
  3. Pre-existing Terminal.SQL assistant remains fully operational at `/sql/`.
  4. Per-user generation limits (5 requests/day) are enforced.
  5. Responsive, clean UI styled with modern aesthetics matching the selected design theme.

### Phase 9: Candidate Review Loop
**Goal**: Implement a triage and maintenance workflow for developer review of Groq Tier 3 generated candidate specifications.
**Depends on**: Phase 7D (produces candidates in `blueprints/candidates/`)
**Key Files**: `scripts/review_candidates.py`, `tests/test_review_candidates.py`
**Success Criteria**:
  1. `scripts/review_candidates.py` lists and inspects specs saved in `blueprints/candidates/`.
  2. Reviewer can accept, reject, or edit candidates with interactive audit validation.
  3. Accepted candidates are promoted to `blueprints/<domain>.json` with updated aliases.
  4. Promotion workflow logs promotion event and flags the domain classifier for retraining.

### Phase 10: Security Review & Report
**Goal**: Conduct a comprehensive security audit of all codebase components and author the project completion report.
**Depends on**: Phase 8, Phase 9
**Key Files**: `docs/SECURITY_REPORT.md`, `docs/FINAL_REPORT.md`, audit scripts
**Success Criteria**:
  1. Security audit verifies non-negotiable rules: zero unvalidated AI strings in Python/HTML, output path traversal sandbox enforcement, and role permission checks on all views.
  2. Per-user rate limiting verified under concurrent test scenarios.
  3. Package security verified: zero `.env` or `db.sqlite3` leaks in generated archives.
  4. Final comprehensive project report compiled summarizing architecture, test results, evaluation metrics, and hosting verification.

---

## Progress

**Execution Order:**
7B → 7C → 7D → 7E → 8 → 9 → 10

| Phase | Status | Focus / Key Artifacts | Completed |
|---|---|---|---|
| **Step 0–7A** | Completed | Setup, Docs, Spec Schema, Base App, Generator, Themes, Packaging, 25 Blueprints | 2026-10-10 |
| **Phase 7B** | Pending Approval | `generator/make_dataset.py`, `generator/split_dataset.py`, `data/train.jsonl`, `data/test.jsonl` | - |
| **Phase 7C** | Pending | Colab Training Handoff specification, `models/domain_clf.joblib`, `models/ner_model/` | - |
| **Phase 7D** | Pending | `generator/engine.py`, `generator/nlp.py`, `generator/llm.py`, 3-tier routing | - |
| **Phase 7E** | Pending | `scripts/evaluate.py`, benchmark comparison | - |
| **Phase 8** | Pending | `web/` Django application, theme selector, download handler, `/sql/` preservation | - |
| **Phase 9** | Pending | `scripts/review_candidates.py`, candidate triage and promotion | - |
| **Phase 10** | Pending | Final security audit, rate limiting verification, project report | - |
