"""Keep private messages in the session, even when SQLite is busy."""
from django.contrib.messages.storage.cookie import CookieStorage
from django.contrib.messages.storage.session import SessionStorage

BUSY_NOTICE = "The database is busy. Refresh and try again."


class PrivateMessageStorage(SessionStorage):
    """A fixed busy notice can survive a locked session database in a cookie."""

    def __init__(self, request, *args, **kwargs):
        super().__init__(request, *args, **kwargs)
        self._notices = CookieStorage(request)

    def _get(self, *args, **kwargs):
        private, _ = super()._get(*args, **kwargs)
        notices, _ = self._notices._get(*args, **kwargs)
        safe = [item for item in (notices or []) if getattr(item, 'message', None) == BUSY_NOTICE]
        return (list(private or []) + safe or None, True)

    def _store(self, messages, response, *args, **kwargs):
        safe = [item for item in messages if item.message == BUSY_NOTICE]
        private = [item for item in messages if item.message != BUSY_NOTICE]
        self._notices._store(safe, response, *args, **kwargs)
        encoded = self.serialize_messages(private) if private else None
        existing = self.request.session.get(self.session_key)
        if encoded != existing:
            if encoded is None:
                self.request.session.pop(self.session_key, None)
            else:
                self.request.session[self.session_key] = encoded
        return []
