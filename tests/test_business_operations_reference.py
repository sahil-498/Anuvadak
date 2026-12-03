"""Generate the reference from its validated spec and exercise a disposable database."""
import json
import subprocess
import sys
from pathlib import Path

from generator import generate
from generator.db_design import describe_design
from generator.spec_schema import AppSpec
from pydantic import ValidationError
import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_reference_finalization_preserves_precision_and_filtered_calculations():
    from generator.llm import _finalize_spec
    raw = json.loads((ROOT / "examples/business_operations_manager.json").read_text(encoding="utf-8"))
    spec = _finalize_spec(raw, raw["theme"])
    payment = next(entity for entity in spec.entities if entity.name == "Payment")
    assert next(field for field in payment.fields if field.name == "amount").decimal_places == 2
    order = next(entity for entity in spec.entities if entity.name == "SalesOrder")
    paid = next(item for item in order.calculations if item.name == "paid_amount")
    assert paid.expression.filters[0].value == "posted"
    paid.expression.filters[0].field = "status__contains"
    with pytest.raises(ValidationError):
        AppSpec.model_validate(spec.model_dump())


def test_generated_business_operations_journey_and_file_backed_races(tmp_path):
    spec = AppSpec.model_validate(json.loads((ROOT / "examples/business_operations_manager.json").read_text(encoding="utf-8")))
    design = describe_design(spec)
    assert len(spec.entities) == 12
    assert any(table["label"] == "StockBalance" and table["unique_together"] for table in design["tables"])
    project = generate.generate_project(spec, tmp_path / "business", base_dir=tmp_path)
    with (project / "config/settings.py").open("a", encoding="utf-8") as stream:
        stream.write("\nDATABASES['default']['TEST'] = {'NAME': str(BASE_DIR / 'business-test.sqlite3')}\n")
    (project / "core/tests/test_business_operations.py").write_text(
        (ROOT / "tests/generated_business_operations_checks.py").read_text(encoding="utf-8"), encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_business_operations", "--noinput", "-v", "2"],
                            cwd=project, env=generate._generated_project_env(), text=True, capture_output=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
