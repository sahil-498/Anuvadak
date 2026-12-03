"""
tests/test_themes.py
====================
Tests for theme functionality in generator/generate.py.

For each theme:
1. Load library.json spec
2. Set the theme
3. Generate into a temporary directory
4. Assert static/theme.css exists and contains the required CSS variables
5. Assert base.html contains "theme.css"

Also tests that an unknown theme raises ValueError.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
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


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestThemes:
    """Test that themes are correctly applied to generated projects."""

    def test_generated_stylesheets_do_not_request_remote_fonts(self, tmp_path):
        generated = generate_project(_load_spec("library"), tmp_path / "library", base_dir=tmp_path)
        for stylesheet in (generated / "static").rglob("*.css"):
            content = stylesheet.read_text(encoding="utf-8").lower()
            assert "https://" not in content
            assert "http://" not in content
            assert "//fonts." not in content

    @pytest.mark.parametrize("theme", ["midnight", "light-clean", "brutalist", "ocean", "forest"])
    def test_theme_file_copied_and_contains_variables(self, tmp_path, theme):
        """Generate a project with each theme and verify theme.css is copied with correct variables."""
        spec = _load_spec("library")
        spec.theme = theme
        output_dir = tmp_path / f"library_{theme}"

        generated = generate_project(spec, output_dir, base_dir=tmp_path)

        # Verify theme.css exists in static directory
        theme_css_path = generated / "static" / "theme.css"
        assert theme_css_path.exists(), f"theme.css not found in static/ for theme {theme}"

        # Verify theme.css contains all required CSS variables
        theme_css_content = theme_css_path.read_text(encoding="utf-8")
        required_vars = [
            "--bg",
            "--surface",
            "--text",
            "--muted",
            "--accent",
            "--border",
            "--radius",
            "--shadow",
            "--font-body",
            "--font-heading",
            "--danger",
        ]
        for var in required_vars:
            assert var in theme_css_content, f"CSS variable {var} not found in theme.css for theme {theme}"

    @pytest.mark.parametrize("theme", ["midnight", "light-clean", "brutalist", "ocean", "forest"])
    def test_base_html_links_theme_css(self, tmp_path, theme):
        """Verify that base.html contains a link to theme.css."""
        spec = _load_spec("library")
        spec.theme = theme
        output_dir = tmp_path / f"library_{theme}_html"

        generated = generate_project(spec, output_dir, base_dir=tmp_path)

        # Verify base.html exists and contains theme.css link
        base_html_path = generated / "templates" / "base.html"
        assert base_html_path.exists(), f"base.html not found for theme {theme}"

        base_html_content = base_html_path.read_text(encoding="utf-8")
        assert "theme.css" in base_html_content, f"base.html does not contain theme.css link for theme {theme}"

    def test_unknown_theme_raises_value_error(self, tmp_path):
        """Test that requesting an unknown theme raises ValueError."""
        spec = _load_spec("library")
        spec.theme = "nonexistent_theme"
        output_dir = tmp_path / "library_unknown"

        with pytest.raises(ValueError, match="Theme .* is not valid"):
            generate_project(spec, output_dir, base_dir=tmp_path)
