# Testing Patterns

**Analysis Date:** 2026-10-11

## Test Framework

**Runner & Environment:**
- **Runner**: `pytest` 9.1.1
- **Plugins**: `anyio`
- **Config**: `pytest.ini` in the `appforge/` root:
  ```ini
  [pytest]
  pythonpath = .
  testpaths = tests
  ```

**Execution Commands:**
```powershell
# Run the complete test suite from appforge root
venv\Scripts\pytest.exe

# Run a specific test suite
venv\Scripts\pytest.exe tests/test_spec.py
venv\Scripts\pytest.exe tests/test_blueprints.py

# Run with verbose output and short traceback
venv\Scripts\pytest.exe -v --tb=short
```

## Test Suites & Coverage

| Test File | Tests | Focus Area |
|---|---|---|
| `tests/test_spec.py` | 72 | Pydantic schema validation: naming regex, limits, allowed types, permission strings |
| `tests/test_blueprints.py` | 88 | Validates all 25 blueprints in `blueprints/` against schema rules, relational integrity, and orphan detection |
| `tests/test_audit_blueprints.py` | 14 | Blueprint repair functions, FK consistency checks, and audit heuristics |
| `tests/test_generate.py` | 14 | End-to-end Jinja2 generation across domains (library, inventory, clinic), sandbox traversal security, `manage.py check`, `migrate`, and generated tests |
| `tests/test_themes.py` | 11 | Theme CSS verification: exact 11 `:root` variables, no forbidden selectors |
| `tests/test_theme_fixes.py` | 5 | Regression tests for theme formatting and missing variable handling |
| `tests/test_package.py` | 1 | ZIP compression, file exclusions (`.env`, `db.sqlite3`), and ReportLab PDF compilation |
| `tests/test_make_dataset.py` | 4 | Mocked Groq request synthesis, JSON validation, and normalizer integration |
| **Total** | **207** | **207 passed (100% green)** |

## Mocking & Isolation Rules

- **Zero Remote Calls**: Tests must never call the real Groq API or make external network requests.
- **Client Overrides**: All functions accepting Groq calls (`make_blueprints`, `make_dataset`, etc.) support a `groq_client` or `client_override` parameter to inject mocks.
- **Subprocess Isolation**: Generator tests run in isolated temporary directories (`tmp_path`) and execute Django management commands using subprocess calls pointed to the virtual environment's python.
