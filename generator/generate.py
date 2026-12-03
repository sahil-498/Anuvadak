"""
generator/generate.py
=====================
Core code-generation engine.

Public API
----------
    generate_project(spec: AppSpec, output_dir: Path, *, base_dir: Path | None = None) -> Path

    Copies fixed files from templates_src/ and renders .j2 Jinja2 templates,
    then runs `makemigrations` via subprocess so migrations ship in the output.
"""
from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import jinja2

from generator.spec_schema import AppSpec, EntitySpec, FieldSpec
from generator.db_design import core_table_name, describe_design, foreign_key_column
from generator.timing import timed

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_HERE = Path(__file__).resolve().parent
_APPFORGE_ROOT = _HERE.parent
_TEMPLATES_SRC = _APPFORGE_ROOT / "templates_src"
_THEMES_DIR = _APPFORGE_ROOT / "themes"
_BUILD_TIMEOUT_SECONDS = 120

# ---------------------------------------------------------------------------
# Security: sandbox output directory
# ---------------------------------------------------------------------------

_DEFAULT_BASE_DIR = Path(sys.argv[0]).resolve().parent if sys.argv else Path.cwd()


def _resolve_and_check(output_dir: Path, base_dir: Path) -> Path:
    """
    Resolve *output_dir* to an absolute path and verify it is under *base_dir*.
    Raises ValueError if the resolved path escapes *base_dir*.
    """
    resolved = output_dir.resolve()
    base_resolved = base_dir.resolve()
    try:
        resolved.relative_to(base_resolved)
    except ValueError:
        raise ValueError(
            f"output_dir {resolved!r} is outside the allowed base directory {base_resolved!r}."
        )
    if resolved == base_resolved:
        raise ValueError("output_dir must be a child of the allowed base directory.")
    # Never allow generation to erase AppForge's source or its ancestors.
    if resolved == _APPFORGE_ROOT or resolved in _APPFORGE_ROOT.parents:
        raise ValueError("output_dir must not contain the AppForge source directory.")
    if resolved.is_relative_to(_APPFORGE_ROOT):
        relative = resolved.relative_to(_APPFORGE_ROOT)
        if relative.parts[0] not in {"generated_output", ".tmp", ".cache"}:
            raise ValueError("Within AppForge, output_dir must be in generated_output, .tmp or .cache.")
    return resolved


# ---------------------------------------------------------------------------
# Jinja2 custom filters
# ---------------------------------------------------------------------------

def _pyrepr(value: Any) -> str:
    """Return repr() of a Python value — safe to embed in generated .py files."""
    return repr(value)


def _pybool(value: bool) -> str:
    return "True" if value else "False"


def _pytuple(lst: list[str]) -> str:
    """Render a list of strings as a Python tuple literal."""
    items = ", ".join(repr(s) for s in lst)
    if len(lst) == 1:
        return f"({items},)"
    return f"({items})"


def _pydict(d: dict[str, str]) -> str:
    """Render a dict[str,str] as a Python dict literal."""
    items = ", ".join(f"{k!r}: {v!r}" for k, v in d.items())
    return "{" + items + "}"


def _pluralize_name(name: str) -> str:
    """Pluralize a PascalCase entity name (same logic as EntityDef.__post_init__)."""
    import re as _re
    verbose = _re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    word = verbose
    word_lower = word.lower()
    if len(word_lower) > 1 and word_lower.endswith("y") and word_lower[-2] not in "aeiou":
        return word[:-1] + "ies"
    if word_lower.endswith(("s", "x", "z", "ch", "sh")):
        return word + "es"
    return word + "s"


def _default_ordering(entity: EntitySpec) -> str:
    """Pick a sensible default ordering field for the entity."""
    field_names = [f.name for f in entity.fields]
    for candidate in ("full_name", "name", "title", "label", "company_name"):
        if candidate in field_names:
            field = next(f for f in entity.fields if f.name == candidate)
            return candidate + "_id" if field.type == "foreignkey" else candidate
    # date fields: prefer descending
    for f in entity.fields:
        if f.type in ("date", "datetime"):
            return f"-{f.name}"
    first_field = entity.fields[0]
    return first_field.name + "_id" if first_field.type == "foreignkey" else first_field.name


def _str_repr(entity: EntitySpec) -> str:
    """Return the body of __str__ for the model — a Python expression string."""
    field_names = [f.name for f in entity.fields]
    for candidate in ("full_name", "name", "title", "label", "company_name", "order_ref", "sku"):
        if candidate in field_names and next(f for f in entity.fields if f.name == candidate).type != "foreignkey":
            return f"str(self.{candidate})"
    # fallback: first text field
    for f in entity.fields:
        if f.type == "text":
            return f"str(self.{f.name})"
    return f'f"{entity.name} #{{self.pk}}"'


# ---------------------------------------------------------------------------
# Build the Jinja2 environment
# ---------------------------------------------------------------------------

def _make_env() -> jinja2.Environment:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(_TEMPLATES_SRC)),
        undefined=jinja2.StrictUndefined,
        autoescape=False,
        keep_trailing_newline=True,
    )
    env.filters["pyrepr"] = _pyrepr
    env.filters["pybool"] = _pybool
    env.filters["pytuple"] = _pytuple
    env.filters["pydict"] = _pydict
    env.filters["pluralize_name"] = _pluralize_name
    env.filters["default_ordering"] = _default_ordering
    env.filters["str_repr"] = _str_repr
    env.filters["upper"] = str.upper
    env.filters["core_table_name"] = core_table_name
    env.filters["foreign_key_column"] = foreign_key_column
    return env


# ---------------------------------------------------------------------------
# Template context builder
# ---------------------------------------------------------------------------

def _split_app_name(app_name: str) -> tuple[str, str]:
    """
    Split PascalCase app_name into (first_word, rest) for the sidebar logo.
    E.g. "LibraryManager" → ("Library", "Manager")
         "Inventory" → ("Inventory", "")
    """
    # Find second capital letter
    match = re.search(r"(?<=[a-zA-Z])(?=[A-Z])", app_name)
    if match:
        idx = match.start()
        return app_name[:idx], app_name[idx:]
    return app_name, ""


def _build_context(spec: AppSpec) -> dict[str, Any]:
    first, rest = _split_app_name(spec.app_name)
    constraints = {}
    unique_constraints = {}
    exactly_one_constraints = {}
    names = set()
    for entity in spec.entities:
        entries = []
        fields = {field.name: field for field in entity.fields}
        for index, rule in enumerate(entity.rules):
            if rule.kind not in {"range", "compare"}:
                continue
            name = "af_" + hashlib.sha256(f"{entity.name.lower()}:{index}".encode()).hexdigest()[:24]
            if name in names:
                raise ValueError("Generated database constraint name collision.")
            names.add(name)
            entries.append({"name": name, "rule": rule, "decimal": fields[rule.field].type == "decimal"})
        constraints[entity.name] = entries
        unique_entries = []
        for index, group in enumerate(entity.unique_together):
            name = "af_" + hashlib.sha256(f"{entity.name.lower()}:unique:{index}".encode()).hexdigest()[:24]
            if name in names:
                raise ValueError("Generated database constraint name collision.")
            names.add(name)
            unique_entries.append({"name": name, "fields": group})
        unique_constraints[entity.name] = unique_entries
        exclusive_entries = []
        for index, group in enumerate(entity.exactly_one):
            name = "af_" + hashlib.sha256(f"{entity.name.lower()}:exactly_one:{index}".encode()).hexdigest()[:24]
            if name in names:
                raise ValueError("Generated database constraint name collision.")
            names.add(name)
            exclusive_entries.append({"name": name, "fields": group})
        exactly_one_constraints[entity.name] = exclusive_entries
    return {
        "app_name": spec.app_name,
        "app_name_first": first,
        "app_name_rest": rest,
        "roles": spec.roles,
        "role_list_repr": repr(spec.roles),
        "entities": spec.entities,
        "constraints": constraints,
        "unique_constraints": unique_constraints,
        "exactly_one_constraints": exactly_one_constraints,
        "reports": [report.model_dump(mode="json") for report in spec.reports],
    }


# ---------------------------------------------------------------------------
# File-level helpers
# ---------------------------------------------------------------------------

def _should_render(path: Path) -> bool:
    """True if *path* ends with .j2 and should be rendered by Jinja2."""
    return path.suffix == ".j2"


def _output_name(rel: str) -> str:
    """Strip the .j2 suffix from a relative template path."""
    if rel.endswith(".j2"):
        return rel[:-3]
    return rel


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

@timed('render_and_migration_seconds')
def generate_project(
    spec: AppSpec,
    output_dir: Path,
    *,
    base_dir: Path | None = None,
    access_requirements: list[str] | None = None,
) -> Path:
    """
    Generate a complete Django project from *spec* into *output_dir*.

    Steps
    -----
    1. Validate that output_dir is under base_dir (security sandbox).
    2. Create output_dir (or clear it if it already exists).
    3. Walk templates_src/:
       - .j2 files → render with Jinja2 → write to output (without .j2 suffix)
       - everything else → copy verbatim
    4. Run makemigrations in a subprocess.

    Returns the resolved output_dir Path.
    """
    if base_dir is None:
        base_dir = _APPFORGE_ROOT

    # Pydantic objects are mutable; revalidate before emitting any code or
    # changing the filesystem, even if the caller supplied an AppSpec.
    spec = AppSpec.model_validate(spec.model_dump())
    from generator.access_requirements import validate_access_requirements
    validate_access_requirements(spec, [] if access_requirements is None else access_requirements)
    describe_design(spec)
    output_dir = _resolve_and_check(output_dir, base_dir)

    # 2. Prepare output directory
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True)

    # 3. Build Jinja2 env and template context
    env = _make_env()
    ctx = _build_context(spec)

    # 4. Walk templates_src and emit files
    for src_path in sorted(_TEMPLATES_SRC.rglob("*")):
        if not src_path.is_file():
            continue

        rel = src_path.relative_to(_TEMPLATES_SRC)
        if "__pycache__" in rel.parts or src_path.suffix == ".pyc":
            continue
        rel_str = str(rel).replace("\\", "/")

        dest_str = _output_name(rel_str)
        dest_path = output_dir / dest_str
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        if _should_render(src_path):
            template = env.get_template(rel_str)
            rendered = template.render(**ctx)
            dest_path.write_text(rendered, encoding="utf-8")
        else:
            shutil.copy2(src_path, dest_path)

    # 5. Copy theme file to static directory
    theme_file = _THEMES_DIR / f"{spec.theme}.css"
    if not theme_file.exists():
        raise ValueError(f"Theme file not found: {theme_file}")
    static_dir = output_dir / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(theme_file, static_dir / "theme.css")

    # 6. Run makemigrations
    _run_makemigrations(output_dir)

    # This installation identity belongs to the generated project, not the
    # spec: two independently generated copies must never share user data.
    (output_dir / "appforge-offline.json").write_text(
        json.dumps({"format": 1, "application_id": str(uuid.uuid4()),
                    "display_name": spec.app_name}, indent=2) + "\n",
        encoding="utf-8",
    )

    return output_dir


def _generated_project_env(env_extra: dict[str, str] | None = None) -> dict[str, str]:
    """Build-time commands use project-local SQLite, never the host database.

    This affects only subprocess startup; packaged settings retain DATABASE_URL
    support for the generated application's eventual deployment.
    """
    # Only operating-system execution necessities cross this boundary. In
    # particular, do not inherit PYTHONPATH, credentials, or database settings.
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT",
               "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "LANG", "LC_ALL", "LC_CTYPE"}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    # Trusted callers can supply a test/startup path explicitly; specs cannot.
    if env_extra and "PYTHONPATH" in env_extra:
        env["PYTHONPATH"] = env_extra["PYTHONPATH"]
    env["DJANGO_SETTINGS_MODULE"] = "config.settings"
    env["PYTHON_DOTENV_DISABLED"] = "1"
    return env


@timed('migration_seconds')
def _run_makemigrations(project_dir: Path) -> None:
    """
    Run `python manage.py makemigrations` inside *project_dir*.
    Raises RuntimeError on failure.
    """
    env = _generated_project_env()
    cmd = [sys.executable, "manage.py", "makemigrations", "--no-input"]
    # Output is deliberately discarded: it cannot grow without bound or leak
    # generated data into worker logs. A new process group permits tree cleanup.
    options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    process = subprocess.Popen(cmd, cwd=str(project_dir), stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                               env=env, **options)
    try:
        returncode = process.wait(timeout=_BUILD_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as exc:
        if os.name == "nt":
            try:
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
            if process.poll() is None:
                process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.wait()
        raise RuntimeError("makemigrations timed out.") from exc
    if returncode != 0:
        raise RuntimeError(
            f"makemigrations failed (exit {returncode})."
        )
