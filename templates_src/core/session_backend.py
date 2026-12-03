"""Retry transient SQLite session-write contention without replaying a view."""
import time
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED

from django.contrib.sessions.backends.base import UpdateError
from django.contrib.sessions.backends.db import SessionStore as DatabaseSessionStore
from django.db import OperationalError, connection


def _sqlite_locked(error):
    cause = getattr(error, '__cause__', None)
    code = getattr(cause, 'sqlite_errorcode', None)
    return (connection.vendor == 'sqlite' and isinstance(error, OperationalError) and
            isinstance(code, int) and code & 0xff in (SQLITE_BUSY, SQLITE_LOCKED))


class SessionStore(DatabaseSessionStore):
    def load(self):
        for attempt in range(21):
            try:
                return super().load()
            except OperationalError as exc:
                if not _sqlite_locked(exc) or attempt == 20:
                    raise
                time.sleep(0.025)

    def save(self, must_create=False):
        for attempt in range(21):
            try:
                return super().save(must_create=must_create)
            except UpdateError as exc:
                error = exc.__context__
                if not _sqlite_locked(error) or attempt == 20:
                    raise
                time.sleep(0.025)
