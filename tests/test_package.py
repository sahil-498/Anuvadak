"""
tests/test_package.py
=====================
Generate the library example and verify ZIP + PDF packaging.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from generator.generate import generate_project
from generator.package import build_package, make_zip
from generator.spec_schema import AppSpec

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
_EXAMPLES_DIR = _ROOT / "examples"


def _load_spec(name: str) -> AppSpec:
    path = _EXAMPLES_DIR / f"{name}.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    return AppSpec.model_validate(raw)


def test_build_package_library(tmp_path):
    spec = _load_spec("library")
    project_dir = tmp_path / "library"
    generated = generate_project(spec, project_dir, base_dir=tmp_path)
    assert generated.exists()

    (generated / "db.sqlite3").write_bytes(b"sqlite-dummy")
    pycache = generated / "__pycache__"
    pycache.mkdir(exist_ok=True)
    (pycache / "models.cpython-312.pyc").write_bytes(b"pyc")

    out_dir = tmp_path / "dist"
    result = build_package(spec, generated, out_dir)

    zip_path = result["zip_path"]
    pdf_path = result["pdf_path"]
    assert zip_path.is_file()
    assert pdf_path.is_file()
    assert pdf_path.stat().st_size > 1000

    with zipfile.ZipFile(zip_path) as zf:
        names = [n.replace("\\", "/") for n in zf.namelist()]

    # Core project files
    assert any(n.endswith("manage.py") for n in names)
    assert any(n.endswith("README.md") for n in names)
    assert any(n.endswith("core/models.py") for n in names)

    # Excluded files must not appear
    assert not any(n.endswith("db.sqlite3") or n.split("/")[-1] == "db.sqlite3" for n in names)
    assert not any("__pycache__" in n for n in names)

    # All paths must be under the top-level project folder
    assert all(n.startswith("library/") for n in names)

    # The README deploy steps depend on these files being present in the zip
    assert any(n.endswith("requirements.txt") for n in names), (
        "requirements.txt missing from zip – README deploy steps need it"
    )
    assert any(n.endswith("Procfile") for n in names), (
        "Procfile missing from zip – README deploy steps need it"
    )
    assert any(n.endswith(".env.example") for n in names), (
        ".env.example missing from zip – README deploy steps need it"
    )

    readme_content = (generated / "README.md").read_text(encoding="utf-8")
    assert spec.app_name in readme_content
    assert "Anuvadak spec" in readme_content
    for entity in spec.entities:
        assert entity.name in readme_content
    for role in spec.roles:
        assert role in readme_content
    assert (
        "pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate"
        in readme_content
    )

    # zip_path inside project_dir must raise ValueError
    with pytest.raises(ValueError, match="zip_path must not be inside project_dir"):
        make_zip(generated, generated / "invalid.zip")


def test_business_setup_in_zip_and_pdf(tmp_path, monkeypatch):
    import generator.package as package

    spec = AppSpec.model_validate({
        "app_name": "LeaveApp", "theme": "forest", "roles": ["manager"],
        "entities": [{"name": "Request", "fields": [
            {"name": "days", "type": "integer"},
            {"name": "status", "type": "choice", "required": True, "options": ["draft", "submitted"]}],
            "permissions": {"manager": "crud"}, "ownership": {"privileged_roles": ["manager"]},
            "rules": [{"kind": "range", "field": "days", "min": 0, "message": "Nonnegative"}],
            "calculations": [{"name": "days_total", "expression": {"op": "field", "field": "days"}}],
            "workflow": {"field": "status", "initial": "draft", "transitions": [
                {"name": "submit", "from_states": ["draft"], "to_state": "submitted", "roles": ["manager"],
                 "effects": [{"kind": "set", "target": "self", "field": "days", "value": {"source": "literal", "value": 1}}]}]}}],
        "reports": [{"name": "pending", "entity": "Request", "operation": "count", "roles": ["manager"]}],
    })
    generated = generate_project(spec, tmp_path / "project", base_dir=tmp_path)
    captured = []
    original = package._p

    def record_text(text, style):
        captured.append(text)
        return original(text, style)

    monkeypatch.setattr(package, "_p", record_text)
    result = build_package(spec, generated, tmp_path / "dist")
    with zipfile.ZipFile(result["zip_path"]) as archive:
        readme = archive.read("project/README.md").decode("utf-8")
    for phrase in ("assign users", "Owner-scoped", "transition buttons", "Transition effects", "Direct ORM", "Calculated values", "Reports"):
        assert phrase in readme
        assert any(phrase in text for text in captured)
    assert "Anuvadak spec" in readme
    assert any("Anuvadak spec" in text for text in captured)
    assert result["pdf_path"].stat().st_size > 1000
