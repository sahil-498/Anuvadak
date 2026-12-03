"""
generator/package.py
====================
Packaging utilities for generated Django projects.

Public API
----------
    make_zip(project_dir: Path, zip_path: Path) -> Path
    make_readme(spec: AppSpec) -> str
    make_pdf(spec: AppSpec, pdf_path: Path) -> Path
    build_package(spec: AppSpec, project_dir: Path, out_dir: Path) -> dict
"""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Paragraph,
    KeepTogether,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from generator.spec_schema import AppSpec
from generator.timing import timed

_EXCLUDED_DIRS = frozenset({"venv", ".venv", ".git", "__pycache__", "staticfiles"})
_EXCLUDED_FILES = frozenset({"db.sqlite3", ".env"})


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _perm_for(entity, role: str) -> str:
    return entity.permissions.get(role, "") or "—"


def _entity_field_summary(entity) -> str:
    return ", ".join(field.name for field in entity.fields)


def _business_setup_notes(spec: AppSpec) -> list[str]:
    notes = []
    if any(entity.rules or entity.workflow or entity.ownership or entity.calculations for entity in spec.entities) or spec.reports:
        notes.append("After setup_roles, assign users to the required Django groups in administration. Superusers have broader access.")
    if any(entity.ownership for entity in spec.entities):
        notes.append("Owner-scoped records are assigned to their creator; privileged roles can access other owners' records. A user who owns records cannot be deleted until those records are resolved.")
    if any(entity.workflow for entity in spec.entities):
        notes.append("Use the available transition buttons to change workflow states. Transitions require the listed role, their declared read or update permission, and access to the record; transition history is recorded.")
    if any(entity.workflow and any(transition.effects for transition in entity.workflow.transitions)
           for entity in spec.entities):
        notes.append("Transition effects run in the same transaction under the caller's permissions. Changes to collection items are locked after the parent workflow starts.")
    if any(entity.rules for entity in spec.entities):
        notes.append("Business validation runs in supported forms, administration and actions. Some rules have database constraints. Direct ORM writes and bulk updates can bypass Python workflow and access rules.")
    if any(entity.system_managed for entity in spec.entities):
        notes.append("System-managed records cannot be created, changed or deleted through ordinary screens or administration, even by superusers. Their create and update role letters authorize declared workflow effects, not direct editing.")
    if any(entity.calculations for entity in spec.entities):
        notes.append("Calculated values are computed when viewed using Decimal arithmetic rounded to four places; related totals include only records the viewer can access.")
    if spec.reports:
        notes.append("Reports are available to their listed roles and aggregate only records accessible to the current user.")
    return notes


def make_zip(project_dir: Path, zip_path: Path) -> Path:
    """
    Zip the generated project.

    Excludes venv/, __pycache__/, *.pyc, db.sqlite3, .env, and staticfiles/.
    Archive paths are relative to a top-level folder named after the project.

    Raises ValueError if zip_path is inside project_dir.
    """
    project_dir = project_dir.resolve()
    zip_path = zip_path.resolve()
    if not project_dir.is_dir():
        raise ValueError("project_dir must be an existing directory")

    if _is_relative_to(zip_path, project_dir):
        raise ValueError("zip_path must not be inside project_dir")

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    top_folder = project_dir.name

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(project_dir.rglob("*")):
            if item.is_dir() or item.is_symlink():
                continue
            parts = item.relative_to(project_dir).parts
            if any(part in _EXCLUDED_DIRS for part in parts):
                continue
            if item.name in _EXCLUDED_FILES or (item.name.startswith(".env.") and item.name != ".env.example"):
                continue
            if item.suffix == ".pyc" or item.name.endswith(".pyc"):
                continue
            rel = item.relative_to(project_dir).as_posix()
            zf.write(item, f"{top_folder}/{rel}")

    return zip_path


def make_readme(spec: AppSpec) -> str:
    """
    Markdown README whose app, entity, and role names come from the spec.
    """
    app = spec.app_name
    entity_lines = [
        f"- **{entity.name}** — {_entity_field_summary(entity)}"
        for entity in spec.entities
    ]
    role_header = "| Role | " + " | ".join(e.name for e in spec.entities) + " |"
    role_sep = "|------|" + "|".join("------" for _ in spec.entities) + "|"
    role_rows = [
        "| "
        + role
        + " | "
        + " | ".join(_perm_for(entity, role) for entity in spec.entities)
        + " |"
        for role in spec.roles
    ]
    entity_bullets = "\n".join(f"- `{name}`" for name in (e.name for e in spec.entities))
    role_bullets = "\n".join(f"- `{role}`" for role in spec.roles)
    notes = _business_setup_notes(spec)
    business_section = "## Business features\n\n" + "\n".join(f"- {note}" for note in notes) + "\n" if notes else ""

    return f"""# {app}

## Overview

**{app}** is a generated Django management application (theme: `{spec.theme}`). Requires Python 3.12 or newer.

### Entities

{chr(10).join(entity_lines)}

### Roles

{role_header}
{role_sep}
{chr(10).join(role_rows)}

Roles in this app:

{role_bullets}

{business_section}
## Run Locally

1. Create and activate a virtual environment:

```bash
python -m venv venv
# Windows
venv\\Scripts\\activate
# macOS / Linux
source venv/bin/activate
```

2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Copy `.env.example` to `.env` and edit secrets as needed:

```bash
cp .env.example .env
```

4. Apply migrations:

```bash
python manage.py migrate
```

5. Create groups for the roles listed above:

```bash
python manage.py setup_roles
```

`setup_roles` also creates a superuser from `ADMIN_USERNAME` and `ADMIN_PASSWORD` in `.env` if that user does not already exist. Alternatively:

```bash
python manage.py createsuperuser
```

6. Start the development server:

```bash
python manage.py runserver
```

Open http://127.0.0.1:8000/ and sign in. You can then manage:

{entity_bullets}

## Environment Variables

Copy `.env.example` to `.env`. Typical keys:

```
SECRET_KEY=replace-with-a-long-random-secret
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1
DATABASE_URL=sqlite:///db.sqlite3
# Optional admin bootstrap: set both, or run createsuperuser
ADMIN_USERNAME=
ADMIN_PASSWORD=
```

For hosting, set `DJANGO_SETTINGS_MODULE=config.production_settings`, supply a random
`SECRET_KEY` of at least 50 characters, and put the public hostname in `ALLOWED_HOSTS`.
Run `migrate`, `setup_roles`, and `collectstatic` using those same settings.

Where a reverse proxy terminates TLS, set `APPFORGE_TRUSTED_PROXY_IPS` to the direct
proxy IPs. Configure the proxy to overwrite `X-Forwarded-Proto` and
`X-Forwarded-For` with one verified value each. Verify HTTPS before enabling
`APPFORGE_HSTS_SECONDS`.

Hosted staff sign in at `/admin/login/` with a password and an authenticator code.
In a private server console, run `python manage.py addstatictoken USERNAME` once
to bootstrap an existing administrator. Submit the administrator password at
admin sign-in, select the recovery device, then submit the password and one-time
code. Add a TOTP device for that user in Django admin and scan its QR code.
Configure `EMAIL_HOST`, `DEFAULT_FROM_EMAIL`, and any SMTP credentials to enable
hosted password recovery. SMTP uses STARTTLS; the default port is 587.

## Deploy Free on Render

1. Push the **{app}** project to a GitHub repository (do not commit `.env` or `db.sqlite3`).
2. On [render.com](https://render.com) create a **Web Service** and connect that repository.
3. Bind the process to `0.0.0.0:$PORT`.
4. Build command: `pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate`
5. Start command: `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --forwarded-allow-ips ''`
6. Apply the hosted settings above and use the public service hostname in `ALLOWED_HOSTS`. Use a managed Postgres `DATABASE_URL` if you need data to survive restarts (the local disk is ephemeral).
7. Note: setup_roles must be run once via Render Shell (paid) or by adding it to the build command.
8. Free web services spin down after idle time; the first request after sleep can be slow.

## Deploy on PythonAnywhere

1. Create a free account at [pythonanywhere.com](https://www.pythonanywhere.com).
2. Upload the **{app}** zip (or `git clone` the repo) into your home directory.
3. Open a Bash console and create a virtualenv, then install requirements:

```bash
mkvirtualenv --python=/usr/bin/python3.12 {app}-env
pip install -r requirements.txt
```

4. Under the **Web** tab, add a new web app with **Manual configuration**.
5. Set source code and working directory to the unpacked **{app}** folder.
6. Point the virtualenv path at `{app}-env`.
7. Edit the WSGI file so it imports `config.wsgi` from that folder (`application`).
8. Apply the hosted settings above and use your public hostname in `ALLOWED_HOSTS`.
9. In a Bash console, from the project folder:

```bash
python manage.py migrate
python manage.py setup_roles
python manage.py collectstatic --noinput
```

10. Reload the web app.

## Common Errors

- **DisallowedHost** — add the public hostname to `ALLOWED_HOSTS`.
- **Missing roles or 403 on CRUD pages** — run `python manage.py setup_roles` so groups exist for {", ".join(spec.roles)}.
- **No superuser** — set `ADMIN_USERNAME` / `ADMIN_PASSWORD` and re-run `setup_roles`, or run `createsuperuser`.
- **Static files 404 in production** — run `collectstatic` and confirm WhiteNoise (or the platform static mapping) is enabled.
- **Database reset on Render** — local SQLite is stored on an ephemeral filesystem; use `DATABASE_URL` pointing at Postgres.
- **ModuleNotFoundError: config** — working directory / WSGI path must be the project root that contains `manage.py` and `config/`.
- **zip / packaging** — never write the archive inside the project folder being zipped.

## Next Steps

- Review permissions for {", ".join(e.name for e in spec.entities)} in `core/registry.py`.
- Adjust field types or add entities in the Anuvadak spec and regenerate rather than editing generated code by hand.
- Replace the default `SECRET_KEY` and admin password before sharing a live URL.
- Add tests under `core/tests/` for workflows specific to **{app}**.
"""


def _p(text: str, style) -> Paragraph:
    return Paragraph(escape(text), style)


def make_pdf(spec: AppSpec, pdf_path: Path) -> Path:
    """
    Render the same README content (overview, entities/roles tables, run,
    env, Render, PythonAnywhere, errors, next steps) with reportlab.
    """
    pdf_path = pdf_path.resolve()
    pdf_path.parent.mkdir(parents=True, exist_ok=True)

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=letter,
        rightMargin=54,
        leftMargin=54,
        topMargin=54,
        bottomMargin=36,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "PkgTitle",
        parent=styles["Heading1"],
        fontSize=20,
        textColor=colors.HexColor("#1a365d"),
        spaceAfter=16,
    )
    heading_style = ParagraphStyle(
        "PkgH2",
        parent=styles["Heading2"],
        fontSize=14,
        textColor=colors.HexColor("#1a365d"),
        spaceBefore=14,
        spaceAfter=8,
    )
    sub_style = ParagraphStyle(
        "PkgH3",
        parent=styles["Heading3"],
        fontSize=12,
        spaceBefore=8,
        spaceAfter=6,
    )
    body = ParagraphStyle(
        "PkgBody",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        spaceAfter=4,
    )
    code = ParagraphStyle(
        "PkgCode",
        parent=styles["Normal"],
        fontName="Courier",
        fontSize=8,
        leading=10,
        leftIndent=12,
        textColor=colors.HexColor("#2d3748"),
        spaceAfter=2,
    )

    story: list[Any] = []
    app = spec.app_name

    story.append(Paragraph(escape(app), title_style))
    story.append(_p("Overview", heading_style))
    story.append(
        _p(
            f"{app} is a generated Django management application (theme: {spec.theme}).",
            body,
        )
    )

    story.append(_p("Entities", sub_style))
    entity_data = [
        [
            Paragraph("<b>Entity</b>", body),
            Paragraph("<b>Fields</b>", body),
        ]
    ]
    for entity in spec.entities:
        entity_data.append(
            [
                Paragraph(escape(entity.name), body),
                Paragraph(escape(_entity_field_summary(entity)), body),
            ]
        )
    entity_table = Table(entity_data, colWidths=[2.0 * inch, 4.5 * inch])
    entity_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(entity_table)
    story.append(Spacer(1, 0.15 * inch))

    story.append(_p("Roles", sub_style))
    role_header = [Paragraph("<b>Entity</b>", body)] + [
        Paragraph(f"<b>{escape(role)}</b>", body) for role in spec.roles
    ]
    role_data = [role_header]
    for entity in spec.entities:
        role_data.append(
            [Paragraph(escape(entity.name), body)]
            + [
                Paragraph(escape(_perm_for(entity, role)), body)
                for role in spec.roles
            ]
        )
    usable_width = 6.5 * inch
    label_width = 1.5 * inch
    col_w = (usable_width - label_width) / len(spec.roles)
    role_table = Table(role_data, colWidths=[label_width] + [col_w] * len(spec.roles), repeatRows=1)
    role_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(role_table)

    notes = _business_setup_notes(spec)
    if notes:
        story.append(KeepTogether([_p("Business features", heading_style), _p(notes[0], body)]))
        for note in notes[1:]:
            story.append(_p(note, body))

    story.append(_p("Run Locally", heading_style))
    for line in (
        "Create a virtual environment: python -m venv venv (then activate venv).",
        "pip install -r requirements.txt",
        "Copy .env.example to .env.",
        "python manage.py migrate",
        "python manage.py setup_roles",
        "Create a superuser with createsuperuser, or set ADMIN_USERNAME and ADMIN_PASSWORD in .env (setup_roles will create that user).",
        "python manage.py runserver",
    ):
        story.append(_p(line, code if line.startswith("python") or line.startswith("pip") or line.startswith("Copy") else body))

    story.append(_p("Environment Variables", heading_style))
    story.append(_p("Copy .env.example to .env. Configure at least:", body))
    for var in (
        "SECRET_KEY",
        "DEBUG",
        "ALLOWED_HOSTS",
        "DATABASE_URL",
        "ADMIN_USERNAME",
        "ADMIN_PASSWORD",
    ):
        story.append(_p(var, code))

    story.append(_p("Deploy Free on Render", heading_style))
    render_steps = [
        f"Push {app} to GitHub. Do not commit .env or db.sqlite3.",
        "Create a Web Service on render.com and connect the repository.",
        "Build: pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate",
        "Start: gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --forwarded-allow-ips ''.",
        "Set DJANGO_SETTINGS_MODULE=config.production_settings, a strong SECRET_KEY, and explicit ALLOWED_HOSTS.",
        "Use a Postgres DATABASE_URL; the filesystem is ephemeral.",
        "Note: setup_roles must be run once via Render Shell (paid) or by adding it to the build command.",
        "Free services sleep after inactivity.",
    ]
    for i, step in enumerate(render_steps, start=1):
        story.append(_p(f"{i}. {step}", body))

    story.append(_p("Deploy on PythonAnywhere", heading_style))
    pa_steps = [
        "Create a free PythonAnywhere account.",
        f"Upload the {app} zip or clone the repository.",
        f"mkvirtualenv and pip install -r requirements.txt ({app}-env).",
        "Add a Manual configuration web app.",
        f"Set source/working directory to the {app} project root.",
        "Point virtualenv and WSGI at config.wsgi:application.",
        "Set DJANGO_SETTINGS_MODULE=config.production_settings, a strong SECRET_KEY, and explicit ALLOWED_HOSTS.",
        "Run migrate, setup_roles, and collectstatic, then reload.",
    ]
    for i, step in enumerate(pa_steps, start=1):
        story.append(_p(f"{i}. {step}", body))

    story.append(_p("Use the hosted README to configure the TLS proxy and SMTP and enroll an administrator in MFA.", body))

    story.append(_p("Common Errors", heading_style))
    for err in (
        "DisallowedHost: add the public hostname to ALLOWED_HOSTS.",
        f"403 / missing groups: python manage.py setup_roles ({', '.join(spec.roles)}).",
        "No superuser: createsuperuser or ADMIN_USERNAME / ADMIN_PASSWORD with setup_roles.",
        "Static 404: collectstatic; confirm WhiteNoise or platform static mapping.",
        "SQLite data lost on Render: switch DATABASE_URL to Postgres.",
        "ModuleNotFoundError config: WSGI working directory must contain manage.py.",
    ):
        story.append(_p(f"- {err}", body))

    story.append(_p("Next Steps", heading_style))
    for step in (
        f"Review permissions for {', '.join(e.name for e in spec.entities)} in core/registry.py.",
        "Change the Anuvadak spec and regenerate instead of hand-editing generated files.",
        "Replace SECRET_KEY and the admin password before going live.",
        f"Add tests under core/tests/ for {app}.",
    ):
        story.append(_p(f"- {step}", body))

    doc.build(story)
    return pdf_path


@timed('packaging_seconds')
def build_package(
    spec: AppSpec,
    project_dir: Path,
    out_dir: Path,
) -> dict[str, Path]:
    """
    Write README.md into the project, zip it, and write a PDF beside the zip.

    Returns dict with keys zip_path and pdf_path.
    """
    project_dir = project_dir.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    (project_dir / "README.md").write_text(make_readme(spec), encoding="utf-8")

    zip_path = make_zip(project_dir, out_dir / f"{spec.app_name}.zip")
    pdf_path = make_pdf(spec, out_dir / f"{spec.app_name}.pdf")

    return {"zip_path": zip_path, "pdf_path": pdf_path}
