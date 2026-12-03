import logging
import re

from django.apps import AppConfig


class _OAuthCallbackLogFilter(logging.Filter):
    """Keep OAuth authorization responses out of development access logs."""

    def filter(self, record):
        message = record.getMessage()
        safe = re.sub(r'(/accounts/google/login/callback/)\?[^\s"\']+', r'\1?[redacted]', message)
        if safe != message:
            record.msg, record.args = safe, ()
        return True


class WebConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "web"
    verbose_name = "Anuvadak Web Interface"

    def ready(self):
        server_logger = logging.getLogger('django.server')
        if not any(isinstance(item, _OAuthCallbackLogFilter) for item in server_logger.filters):
            server_logger.addFilter(_OAuthCallbackLogFilter())
        from django.contrib.auth.signals import user_logged_out
        from web.models import TerminalPending
        def clear_terminal(sender, request, user, **kwargs):
            if request and user and request.session.session_key:
                TerminalPending.objects.filter(user=user, session_key=request.session.session_key).delete()
        user_logged_out.connect(clear_terminal, weak=False, dispatch_uid="web.clear_terminal_on_logout")
