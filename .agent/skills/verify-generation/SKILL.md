---
name: verify-generation
description: Run the full generation and smoke-test cycle after changes to templates_src/, generator/generate.py, themes/, or spec_schema.py. Use this skill whenever any of those files are modified, even minor edits, to confirm generated projects are valid before committing.
---

# Verify Generation

Run this after touching `templates_src/`, `generator/generate.py`, `themes/`, or `spec_schema.py`.

## Steps

1. **pytest** — run `pytest` from `appforge/`. Record the summary line (e.g. `72 passed in 4.3s`). If it fails, stop and report.

2. **Generate the three examples** — for each of `examples/library.json`, `examples/inventory.json`, `examples/clinic.json`, run `generate_project` into `generated_output/<name>/`. Use separate commands; do not chain with `&&`.

3. **Smoke-test each output** — inside each generated folder:
   - `python manage.py check`
   - `python manage.py migrate --run-syncdb`
   - Confirm these paths exist: `static/theme.css`, `static/css/app.css`, `core/migrations/`

4. **Report** — one line per example: `library ✓`, `inventory ✓`, `clinic ✓` or `FAIL: <what failed>`.

5. **On second failure** — stop immediately and report the error. Do not attempt a third fix.

## Constraints

- Never edit `base_app/`, `docs/`, or any value inside `themes/*.css`.
- Never change theme names or CSS variable values.
- The venv is at `venv/`; activate with `venv\Scripts\Activate.ps1` on Windows PowerShell.
