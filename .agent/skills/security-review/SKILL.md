---
name: security-review
description: Security checklist for changes to generate.py, llm.py, package.py, or the web UI. Run this skill before finishing any step that touches those files to catch injection, traversal, permission, and secret-leakage issues before they reach git.
---

# Security Review

Run before finishing any step that changes `generate.py`, `llm.py`, `package.py`, or the web UI.

Report each finding as **CRITICAL**, **HIGH**, or **LOW**. A clean run ends with `Security review passed.`

## Checklist

**Injection (CRITICAL if found)**
- No unvalidated string from user input, LLM output, or spec reaches Python `exec`/`eval`, a template source, or a file path.
- All strings emitted into generated Python use `repr()` or `json.dumps`.
- Groq output is treated as data only — parsed into patch ops, never executed.

**Path traversal (CRITICAL if found)**
- Output paths are resolved and confirmed to be inside the allowed base directory before any write.
- Zip entry names are sanitised; no `..` components.
- Theme filenames are validated against the known set before being opened.

**Permissions (HIGH if found)**
- Every generated view checks the active user's role on every request.
- Hidden or disabled UI elements are not the sole access control.

**Secrets (HIGH if found)**
- No API keys, passwords, or `.env` values appear in source, logs, test fixtures, or git history.
- Tests use fakes or mocks; no real Groq calls or network requests.

**Groq output bounds (HIGH if found)**
- Patch op lists are capped at 20 items before processing.
- Each op is validated against the allowed op types before being applied.

**Test hygiene (LOW if found)**
- All tests use fakes; `monkeypatch` or equivalent replaces any real HTTP client.
