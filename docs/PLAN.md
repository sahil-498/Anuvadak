# Anuvadak Project Plan

## Goals

- **LLM output is limited to validated JSON specs.** All code comes from Jinja2 templates, removing LLM-written code from the output entirely.
- **Minimise provider usage.** Blueprint retrieval can serve suitable requests without a provider call; actual rates require measurement.
- **Deterministic generation.** The same validated spec produces the same application code; independent generations include distinct installation identity metadata and are not necessarily byte-for-byte identical.

> The system does _not_ claim generated apps are 100% correct or 100% secure. The security rules (see ARCHITECTURE.md) reduce risk; a developer review is still expected before production deployment.

---

## Scope

**In scope**
- Bounded management applications with CRUD, optional validation, ownership, workflows, calculated values, transactional effects and predefined reports (see SPEC_FORMAT.md).
- Generated apps use: SQLite by default with optional `DATABASE_URL`; Django auth with custom signup; roles via Django Groups; server-rendered templates; plain CSS.
- Free hosting targets: Render and PythonAnywhere.
- Groq, with Gemini fallback when configured, supplies specification data.

**Out of scope**
- Arbitrary business code and unbounded workflow platforms. Portal preparation and builds can run as separate background jobs.
- SPAs, React/Vue, or Django REST Framework.
- Offline or local LLMs.

---

## Milestones (build order)

1. **Spec schema and auto-repair** — Pydantic models, limits, deterministic repair module.
2. **Hand-built base app** — `base_app/` as the reference Django project that templates are derived from.
3. **Jinja2 generator** — `generator/generate.py` rendering all Django files from `templates_src/`.
4. **Themes** — CSS files for `midnight`, `light-clean`, `brutalist`, `ocean`, `forest` in `themes/`.
5. **Zip and PDF** — `generator/package.py`; ReportLab hosting-instructions PDF bundled in the archive.
6. **Blueprint library** — 20–25 domain blueprints validated by hand; `examples/` contains library, inventory, and clinic specs.
7. **Groq dataset generation** — `generator/make_dataset.py` produces `data/dataset.jsonl`, split into `train.jsonl` and `test.jsonl`.
8. **Colab training** — TF-IDF + LR domain classifier (`models/domain_clf.joblib`) and spaCy NER (`models/ner_model/`); classification accuracy and NER F-scores recorded in `data/stats.jsonl`.
9. **Spec Engine with Groq integration** — `generator/engine.py` wiring all three decision tiers; disk cache; per-request logging to `data/stats.jsonl`.
10. **Evaluation** — `scripts/evaluate.py` benchmarks Groq-only vs TF-IDF vs full NLP engine: valid-spec rate, tier distribution, Groq tokens per request.
11. **Web UI** — Anuvadak Django website in `web/`; Terminal.SQL assistant remains at `/sql/`.
12. **Candidate-review and retraining loop** — `scripts/review_candidates.py` triages `blueprints/candidates/`; accepted specs are promoted and record that retraining needs separate review; retraining is not automatic.
13. **Security review and project report** — final audit against security rules; write-up for submission.

---

## Success Metrics

- **Valid-spec rate** — share of requests that produce a spec passing Pydantic validation (target ≥ 95 %).
- **Zero-Groq rate** — share of requests served from a blueprint with zero Groq calls (target ≥ 50 %).
- **Average Groq tokens per request** — across all tiers combined (lower is better).
- **Generated project passes its own tests** — `pytest` on the output of at least the library, inventory, and clinic specs must pass with zero failures.
