# Codebase Structure

**Analysis Date:** 2026-10-11

## Directory Layout

```
appforge/
├── base_app/              # READ-ONLY hand-built reference project (library); never edit
├── blueprints/            # Validated spec wrappers (25 domains, e.g. bookstore, clinic, gym)
│   └── candidates/        # Groq-generated specs awaiting developer review (planned)
├── data/                  # master dataset.jsonl, train.jsonl, test.jsonl, stats.jsonl (git-ignored)
├── docs/                  # PLAN.md, SPEC_FORMAT.md, ARCHITECTURE.md (reference only)
├── examples/              # Seed specs: library.json, inventory.json, clinic.json
├── generator/             # Core code generation engine & pipeline
│   ├── spec_schema.py     # Pydantic models & validation rules
│   ├── generate.py        # Jinja2 template rendering into project folder
│   ├── package.py         # ZIP archive and PDF generation
│   ├── make_blueprints.py # Blueprint compilation & normalization
│   ├── make_dataset.py    # Synthetic dataset generator
│   ├── split_dataset.py   # Stratified train/test splitter
│   ├── engine.py          # Spec Engine 3-tier routing & repair (planned)
│   ├── nlp.py             # TF-IDF domain classifier + spaCy NER (planned)
│   └── llm.py             # Groq API client with backoff & JSON mode (planned)
├── models/                # Trained ML models (domain_clf.joblib, ner_model/) (planned)
├── scripts/               # Developer tools & utilities
│   ├── audit_blueprints.py# Blueprint linter & repair rules
│   ├── fix_blueprints.py  # Blueprint migration/fix utility
│   ├── evaluate.py        # Pipeline benchmark script (planned)
│   └── review_candidates.py # Candidate triage tool (planned)
├── templates_src/         # Jinja2 template sources for generated Django apps
│   ├── config/            # Django project settings, urls, wsgi
│   ├── core/              # core app models.py.j2, registry.py.j2, views, forms
│   ├── templates/         # HTML template sources (base, core, registration)
│   ├── static/            # Static assets (css/app.css, theme.css placeholder)
│   ├── manage.py          # manage.py entry point
│   ├── Procfile           # Render deployment Procfile
│   ├── requirements.txt   # Generated app dependencies
│   └── README.md          # Generated app user instructions
├── themes/                # midnight, light-clean, brutalist, ocean, forest (.css) + themes.json
├── tests/                 # pytest test suite
│   ├── test_audit_blueprints.py
│   ├── test_blueprints.py
│   ├── test_generate.py
│   ├── test_make_dataset.py
│   ├── test_package.py
│   ├── test_spec.py
│   ├── test_theme_fixes.py
│   └── test_themes.py
├── web/                   # AppForge website (planned); preserves /sql/ assistant
├── .agent/                # IDE agent configurations & skills
├── .planning/             # GSD codebase maps, state, and phase roadmaps
├── .env.example           # Environment template
├── pytest.ini             # Pytest configuration
├── requirements.txt       # Project root Python dependencies
└── AGENTS.md              # Instructions for coding agents (mirrored to CLAUDE.md & GEMINI.md)
```

## Key File Locations

**Specification & Validation:**
- `generator/spec_schema.py`: `AppSpec`, `EntitySpec`, `FieldSpec`, `BlueprintWrapper`, `PatchOp`

**Code Generation & Packaging:**
- `generator/generate.py`: `generate_project(spec, output_dir, base_dir)`
- `generator/package.py`: `make_zip()`, `make_pdf()`, `build_package()`

**Blueprints & Dataset:**
- `blueprints/*.json`: 25 audited domain specs
- `generator/make_blueprints.py`: `main()`, normalization & Groq prompting
- `generator/make_dataset.py`: `main()`, prompt synthesis & spec generation
- `generator/split_dataset.py`: `main()`, stratified 100-test split

**Testing & Verification:**
- `pytest.ini`: Root configuration
- `tests/test_spec.py`: Pydantic validation tests
- `tests/test_generate.py`: End-to-end generation, migration, and test runner
- `tests/test_package.py`: Zip and PDF packaging verification
- `tests/test_blueprints.py`: Schema compliance across all 25 domain blueprints
