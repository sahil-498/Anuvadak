---
name: step-wrap-up
description: Finalize a build step once pytest passes — update docs, sync mirror files, and propose a commit message. Use this skill at the end of every completed step to keep AGENTS.md, CLAUDE.md, and GEMINI.md in sync and produce a consistent commit message.
---

# Step Wrap-Up

Run this when a build step is finished and all tests pass.

## Steps

1. **pytest** — run `pytest` from `appforge/`. Record the summary line. Stop and report if anything fails.

2. **Edit AGENTS.md only** — update these sections (others only if this step directly changed them):
   - Section 13 *Current status*: move the finished step from "In progress" to "Done"; update "Next".
   - Section 4 *Folder map*: add or correct tags on any new files or folders this step introduced.
   - Section 11 *Testing*: update the suite list and the slow-test note if new suites were added.

3. **Sync mirror files** — copy `AGENTS.md` verbatim over `CLAUDE.md` and `GEMINI.md`. Do not edit those files directly.

4. **Show diff and propose commit** — run `git diff --stat` (no commit). Then propose a commit message in the form `Step N: <short phrase>` (e.g. `Step 6: zip and PDF packaging`). Do not run `git commit`.

## Constraints

- Only `AGENTS.md`, `CLAUDE.md`, and `GEMINI.md` are touched here; no source files.
- Never rewrite history or force-push.
- Never commit `.env`, `db.sqlite3`, `generated_output/`, `.cache/`, `.tmp/`, `data/`, or `venv/`.
