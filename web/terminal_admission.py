"""Durable admission accounting for Terminal.SQL provider-backed requests."""
import logging
from datetime import timedelta

from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from web.models import TerminalQueryAttempt


logger = logging.getLogger(__name__)


class TerminalLimited(Exception):
    pass


@transaction.atomic
def reserve(user):
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [1095124551, 2])
    now = timezone.now()
    day_ago = now - timedelta(days=1)
    # On SQLite, begin with an insert to acquire the writer lock before reads.
    attempt = TerminalQueryAttempt.objects.create(user=user, lease_until=now + timedelta(minutes=15))
    attempts = TerminalQueryAttempt.objects.exclude(pk=attempt.pk)
    active = attempts.filter(lease_until__gt=now)
    if active.filter(user=user).exists() or active.count() >= settings.APPFORGE_TERMINAL_MAX_ACTIVE:
        raise TerminalLimited("Terminal.SQL is busy. Try again shortly.")
    if (attempts.filter(user=user, created_at__gte=now - timedelta(hours=1)).count() >= settings.APPFORGE_TERMINAL_USER_HOURLY_LIMIT
            or attempts.filter(created_at__gte=day_ago).count() >= settings.APPFORGE_TERMINAL_DAILY_LIMIT):
        raise TerminalLimited("Terminal.SQL query limit reached. Try again later.")
    expired = list(attempts.filter(created_at__lt=day_ago).values_list("pk", flat=True)[:100])
    if expired:
        TerminalQueryAttempt.objects.filter(pk__in=expired).delete()
    return attempt.pk


def release(attempt_id):
    try:
        TerminalQueryAttempt.objects.filter(pk=attempt_id).update(lease_until=None)
    except DatabaseError:
        logger.warning("TERMINAL_QUERY_LEASE_RELEASE_FAILED")
