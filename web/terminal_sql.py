"""Isolated SQLite demo executor; never connect to the portal database."""
import os
from pathlib import Path
import re
import sqlite3
import time

from django.conf import settings

TABLES = {"core_location", "core_sensor"}
FUNCTIONS = {"count", "sum", "avg", "min", "max", "lower", "upper", "length", "coalesce", "ifnull", "abs", "round"}
SCHEMA = "core_location(id, name, building_number); core_sensor(id, serial_number, sensor_type, location_id, last_calibration_date, is_active)"


def database_path():
    target = Path(getattr(settings, "TERMINAL_SQL_DATABASE", settings.BASE_DIR / "data" / "terminal_sql_demo.sqlite3")).resolve()
    portal = Path(settings.DATABASES["default"]["NAME"]).resolve()
    if target == portal or (target.exists() and portal.exists() and os.path.samefile(target, portal)):
        raise ValueError("Demo and portal databases must be separate")
    return target


def initialize():
    target = database_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(target) as db:
        db.executescript("CREATE TABLE IF NOT EXISTS core_location (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, building_number INTEGER NOT NULL); CREATE TABLE IF NOT EXISTS core_sensor (id INTEGER PRIMARY KEY, serial_number TEXT NOT NULL UNIQUE, sensor_type TEXT NOT NULL, location_id INTEGER NOT NULL REFERENCES core_location(id), last_calibration_date TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1);")


def translate(question):
    # Construct providers only after an authorized request, never at import.
    from generator.make_dataset import GroqProvider, GeminiProvider
    key = next((os.environ.get(name, "").strip() for name in ("GROQ_API_KEY_1", "GROQ_API_KEY_2", "GROQ_API_KEY_3", "GROQ_API_KEY") if os.environ.get(name, "").strip()), "")
    if key:
        provider = GroqProvider(name="terminal", api_key=key, model=os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b"))
    else:
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            raise ValueError("Provider unavailable")
        from google.genai.types import HttpOptions, HttpRetryOptions
        provider = GeminiProvider(
            name="terminal", api_key=key, model=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
            http_options=HttpOptions(timeout=30000, retry_options=HttpRetryOptions(attempts=1)),
        )
    return provider.generate(system="Return exactly one SQLite SELECT, INSERT, UPDATE, or DELETE statement, with no markdown. Only these tables exist: " + SCHEMA, user=question, max_tokens=500).strip()


def execute(sql, *, validate_only=False):
    if not isinstance(sql, str) or len(sql) > 10000:
        raise ValueError("Unsupported SQL")
    match = re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE)\b", sql, re.I)
    if not match:
        raise ValueError("Unsupported SQL")
    operation = match.group(1).upper()
    changes = {"INSERT": sqlite3.SQLITE_INSERT, "UPDATE": sqlite3.SQLITE_UPDATE, "DELETE": sqlite3.SQLITE_DELETE}
    expected = changes.get(operation)
    def authorizer(action, first, second, database, trigger):
        if trigger or (database not in (None, "main")):
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            return sqlite3.SQLITE_OK if first in TABLES else sqlite3.SQLITE_DENY
        if action in changes.values():
            return sqlite3.SQLITE_OK if action == expected and first in TABLES else sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION:
            return sqlite3.SQLITE_OK if (second or "").lower() in FUNCTIONS else sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_DENY
    target = database_path()
    db = sqlite3.connect(target.as_uri() + "?mode=rw", uri=True, timeout=2)
    try:
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
        db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 20_000)
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 100)
        db.execute("PRAGMA foreign_keys = ON")
        if expected and not validate_only:
            db.execute("BEGIN IMMEDIATE")
        db.set_authorizer(authorizer)
        deadline = time.monotonic() + 1.0
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        cursor = db.execute(("EXPLAIN " if validate_only else "") + sql)
        if validate_only:
            return operation, None
        if expected:
            affected = cursor.rowcount
            db.set_authorizer(None)
            db.commit()
            return operation, {"affected": affected}
        rows = cursor.fetchmany(101)
        columns = [item[0] for item in cursor.description]
        return operation, {"columns": columns, "rows": rows[:100], "truncated": len(rows) > 100}
    finally:
        db.close()
