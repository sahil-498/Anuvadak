"""
tests/test_theme_fixes.py
==========================
Tests for theme CSS variable usage and file structure.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
_TEMPLATES_SRC = _ROOT / "templates_src"
_THEMES_DIR = _ROOT / "themes"
_EXAMPLES_DIR = _ROOT / "examples"

# Add appforge root to sys.path so generator imports work
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from generator.spec_schema import AppSpec
from generator.generate import generate_project


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_spec(name: str) -> AppSpec:
    """Load and validate a spec from examples/<name>.json."""
    path = _EXAMPLES_DIR / f"{name}.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    return AppSpec.model_validate(raw)


def _find_all_files(suffixes: tuple[str, ...], root: Path) -> list[Path]:
    """Recursively find all files with given suffixes under root."""
    files = []
    for suffix in suffixes:
        files.extend(root.rglob(f"*{suffix}"))
    return files


def _extract_css_vars(content: str) -> set[str]:
    """Extract all var(--name) usages from content."""
    pattern = r'var\(--([a-zA-Z0-9-]+)\)'
    return set(re.findall(pattern, content))


def _extract_css_var_declarations(content: str) -> set[str]:
    """Extract all --name: declarations from CSS content."""
    pattern = r'--([a-zA-Z0-9-]+)\s*:'
    return set(re.findall(pattern, content))


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestThemeFixes:
    """Tests for theme CSS variable usage and file structure."""

    def test_no_undefined_css_vars(self):
        """No undefined CSS variables are used in templates_src/."""
        # Allowed variable names
        allowed_vars = {
            "bg", "surface", "text", "muted", "accent", "border",
            "radius", "shadow", "font-body", "font-heading", "danger"
        }

        # Parse app.css to get its own variable declarations
        app_css_path = _TEMPLATES_SRC / "static" / "css" / "app.css"
        app_css_content = app_css_path.read_text(encoding="utf-8")
        app_css_vars = _extract_css_var_declarations(app_css_content)
        allowed_vars.update(app_css_vars)

        # Find all .css, .html, .j2 files under templates_src/
        files = _find_all_files((".css", ".html", ".j2"), _TEMPLATES_SRC)

        undefined_vars = {}
        for file_path in files:
            content = file_path.read_text(encoding="utf-8")
            used_vars = _extract_css_vars(content)
            undefined = used_vars - allowed_vars
            if undefined:
                undefined_vars[str(file_path.relative_to(_TEMPLATES_SRC))] = undefined

        assert not undefined_vars, (
            f"Undefined CSS variables found:\n"
            + "\n".join(f"  {f}: {v}" for f, v in undefined_vars.items())
        )

    def test_stylesheet_renamed(self):
        """templates_src/static/css/app.css exists, theme.css does NOT exist."""
        app_css_path = _TEMPLATES_SRC / "static" / "css" / "app.css"
        theme_css_path = _TEMPLATES_SRC / "static" / "css" / "theme.css"

        assert app_css_path.exists(), f"templates_src/static/css/app.css does not exist"
        assert not theme_css_path.exists(), f"templates_src/static/css/theme.css should not exist"

        # No file under templates_src/ references "css/theme.css"
        files = _find_all_files((".css", ".html", ".j2", ".py"), _TEMPLATES_SRC)
        for file_path in files:
            content = file_path.read_text(encoding="utf-8")
            if "css/theme.css" in content:
                assert False, f"{file_path.relative_to(_TEMPLATES_SRC)} references 'css/theme.css'"

    def test_theme_link_order(self, tmp_path):
        """In generated base.html, theme.css link comes before css/app.css link."""
        spec = _load_spec("library")
        output_dir = tmp_path / "library"
        generated = generate_project(spec, output_dir, base_dir=tmp_path)

        # Check generated base.html
        base_html_path = generated / "templates" / "base.html"
        assert base_html_path.exists(), f"Generated base.html not found at {base_html_path}"
        base_html_content = base_html_path.read_text(encoding="utf-8")

        # Both links should be present
        assert "theme.css" in base_html_content, "theme.css link not found in base.html"
        assert "css/app.css" in base_html_content, "css/app.css link not found in base.html"

        # theme.css should come before css/app.css
        theme_idx = base_html_content.index("theme.css")
        app_css_idx = base_html_content.index("css/app.css")
        assert theme_idx < app_css_idx, (
            f"theme.css should appear before css/app.css in base.html "
            f"(theme at {theme_idx}, app.css at {app_css_idx})"
        )

        # Both static files should exist in output
        assert (generated / "static" / "theme.css").exists(), "static/theme.css not in output"
        assert (generated / "static" / "css" / "app.css").exists(), "static/css/app.css not in output"

    def test_danger_in_every_theme(self):
        """Each theme file in themes/*.css contains --danger:."""
        theme_files = list(_THEMES_DIR.glob("*.css"))
        assert theme_files, f"No theme files found in {_THEMES_DIR}"

        for theme_file in theme_files:
            if theme_file.name == "themes.json":
                continue
            content = theme_file.read_text(encoding="utf-8")
            assert "--danger:" in content, (
                f"Theme file {theme_file.name} does not contain --danger: declaration"
            )

    def test_no_hardcoded_danger(self):
        """The string #f85149 does not appear anywhere in templates_src/."""
        files = _find_all_files((".css", ".html", ".j2", ".py", ".json", ".md"), _TEMPLATES_SRC)

        for file_path in files:
            content = file_path.read_text(encoding="utf-8")
            if "#f85149" in content:
                assert False, (
                    f"Hardcoded danger color #f85149 found in "
                    f"{file_path.relative_to(_TEMPLATES_SRC)}"
                )
