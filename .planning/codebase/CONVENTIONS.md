# Coding Conventions

**Analysis Date:** 2026-10-11

## Naming Patterns

**Spec Schema Elements (Strictly Enforced by Pydantic):**
- **App Names:** PascalCase, matches `^[A-Z][A-Za-z0-9]{0,40}$`. Never reserved names: `django`, `test`, `admin`, `auth`, `sessions`, `contenttypes`, `messages`, `staticfiles`.
- **Entity Names:** PascalCase, matches `^[A-Z][A-Za-z0-9]{0,40}$`. Unique case-insensitively across the spec. Maximum 15 per app.
- **Field Names:** snake_case, matches `^[a-z][a-z0-9_]{0,40}$`. No double underscores `__`, must not end with `_` or `_id`. Never named `id`. Unique case-insensitively within an entity. Maximum 20 per entity.
- **Roles:** snake_case, matches `^[a-z][a-z0-9_]{0,30}$`. No double underscores `__`. Maximum 6 per app.
- **Field Types:** Exact lowercase strings: `text`, `longtext`, `integer`, `decimal`, `boolean`, `date`, `datetime`, `choice`, `foreignkey`. Never Django class names (`CharField`, `ForeignKey`, etc.) or generic `string`.
- **ForeignKeys:** Reference target entity using key `to` (PascalCase entity name), never `target_entity`.
- **Choice Fields:** List of allowed values using key `options` (2 to 8 options), never `choices`.

**Python Code:**
- Module names: lowercase snake_case (`spec_schema.py`, `generate.py`).
- Functions & variables: snake_case (`generate_project`, `make_zip`).
- Classes & Pydantic Models: PascalCase (`AppSpec`, `BlueprintWrapper`).
- Constants & private module helpers: UPPER_SNAKE_CASE (`VALID_THEMES`) and `_leading_underscore` (`_resolve_and_check`).

## Code Style & Safety Rules

**Template Generation (`generator/generate.py`):**
- Jinja2 environment configured with `undefined=StrictUndefined`.
- Dynamic values rendered into Python code must use `repr()` or `json.dumps()` to guarantee syntax escaping.
- Generated app label is always `core`.
- Sandboxing: Output path must stay inside the allowed base directory; path traversal is rejected.

**CSS & Themes:**
- Each theme in `themes/<name>.css` is a single `:root` block with exactly 11 variables:
  `--bg`, `--surface`, `--text`, `--muted`, `--accent`, `--border`, `--danger`, `--radius`, `--shadow`, `--font-body`, `--font-heading`.
- No hard-coded colors, radii, or fonts in `templates_src/`. Only CSS variables via `var(--...)`.

**Agent & Documentation Invariants:**
- `AGENTS.md`, `CLAUDE.md`, and `GEMINI.md` are mirrors and must remain identical.
- Never edit `base_app/` (it is a read-only reference).
- Generated views check user group permissions on every request; UI hiding is not considered security.

## Testing Patterns

- Run tests via `pytest` from the project root.
- Never use real network or Groq API calls in unit or integration tests (use mocks or test fixtures).
- Every generated project must be able to run and pass `manage.py check`, `migrate`, and its own test suite.
