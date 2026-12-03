"""Repeat generated concurrency checks using disposable SQLite files."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from generator import generate
from generator.spec_schema import AppSpec

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("example,modules", [
    ("leave_approvals", [("generated_leave_checks.py", "SQLiteClaimTests")]),
    ("library_circulation", [("generated_library_checks.py", "CirculationTests"),
                             ("generated_library_checks.py", "SQLiteStockTests")]),
    ("sales_inventory", [("generated_sales_checks.py", "SalesTests"),
                         ("generated_sales_checks.py", "SalesSQLiteTests"),
                         ("generated_collection_races.py", "CollectionAdminChecks"),
                         ("generated_collection_races.py", "CollectionRaceChecks"),
                         ("generated_file_contention_checks.py", "FileLockChecks")]),
])
def test_generated_concurrency_against_sqlite_files(tmp_path, example, modules):
    raw = json.loads((ROOT / "examples" / f"{example}.json").read_text(encoding="utf-8"))
    if example == "library_circulation":
        raw["roles"].append("assistant")
        for entity in raw["entities"]:
            entity["permissions"]["assistant"] = "r" if entity["name"] == "CirculationEvent" else "ru"
            if entity["name"] == "Loan":
                entity["workflow"]["transitions"][0]["roles"].append("assistant")

    project = generate.generate_project(AppSpec.model_validate(raw), tmp_path / example, base_dir=tmp_path)
    database = (tmp_path / f"{example}_test.sqlite3").resolve()
    assert database.is_relative_to(tmp_path.resolve()) and not database.exists()
    settings = project / "config" / "settings.py"
    with settings.open("a", encoding="utf-8") as stream:
        stream.write(f"\nDATABASES['default']['TEST'] = {{'NAME': {str(database)!r}}}\n")

    # Check both the main connection and every worker connection against the
    # actual SQLite database_list, not merely Django's configured name.
    verification = f'''
from pathlib import Path as _TestPath
from django.db import connection as _test_connection
from django.db.backends.signals import connection_created as _connection_created

def _verify_file_connection(sender=None, connection=None, **kwargs):
    conn = connection or _test_connection
    actual = conn.connection.execute("PRAGMA database_list").fetchone()[2]
    assert actual and _TestPath(actual).resolve() == _TestPath({str(database)!r}).resolve(), actual
    assert _TestPath(actual).is_file()

def setUpModule():
    _test_connection.ensure_connection()
    _verify_file_connection(connection=_test_connection)
    _connection_created.connect(_verify_file_connection, weak=False)

def tearDownModule():
    _connection_created.disconnect(_verify_file_connection)
'''
    selected = []
    for index, (source, test_class) in enumerate(modules):
        module = f"test_file_race_{index}"
        content = (ROOT / "tests" / source).read_text(encoding="utf-8")
        (project / "core" / "tests" / f"{module}.py").write_text(content + verification, encoding="utf-8")
        selected.append(f"core.tests.{module}.{test_class}")

    result = subprocess.run([sys.executable, "manage.py", "test", *selected, "--noinput", "-v", "2"],
                            cwd=project, env=generate._generated_project_env(),
                            text=True, capture_output=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    match = re.search(r"Ran (\d+) tests?", result.stderr)
    assert match, result.stderr
    print(f"{example}: {match.group(1)} file-backed SQLite checks passed")
