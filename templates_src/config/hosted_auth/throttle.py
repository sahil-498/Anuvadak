import ipaddress
import unicodedata
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import OperationalError, connection, transaction
from django.http import HttpResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac


class LoginLimitReached(Exception):
    pass


def _account_key(identifier, accepts_email):
    identifier = unicodedata.normalize("NFKC", identifier.strip())
    user_model = get_user_model()
    if accepts_email and "@" in identifier:
        users = user_model.objects
        if not users.filter(username=identifier).exists():
            matches = list(users.filter(email__iexact=identifier).values_list("username", flat=True)[:2])
            if len(matches) == 1:
                identifier = matches[0]
    return identifier.casefold()


def limit_login(request, window_model, *, accepts_email=False):
    """Share an atomic budget for password attempts across sign-in surfaces."""
    try:
        peer = str(ipaddress.ip_address(
            getattr(request, "trusted_client_ip", request.META.get("REMOTE_ADDR", ""))
        ))
    except ValueError:
        peer = "unknown"
    ip_limit = settings.APPFORGE_AUTH_ATTEMPTS
    account_limit = settings.APPFORGE_ACCOUNT_AUTH_ATTEMPTS
    now = timezone.now()
    cutoff = now - timedelta(seconds=settings.APPFORGE_AUTH_WINDOW_SECONDS)
    table = connection.ops.quote_name(window_model._meta.db_table)
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            identifier = request.POST.get("username", "")[:254]
            buckets = [("ip", peer, ip_limit)]
            if identifier.strip():
                buckets.append(("account", _account_key(identifier, accepts_email), account_limit))
            for kind, value, limit in buckets:
                if limit < 1:
                    raise LoginLimitReached
                digest = salted_hmac(f"appforge.login.{kind}", value, algorithm="sha256").hexdigest()
                cursor.execute(
                    f"INSERT INTO {table} (key, started_at, attempts) VALUES (%s, %s, 1) "
                    f"ON CONFLICT(key) DO UPDATE SET "
                    f"started_at=CASE WHEN {table}.started_at <= %s THEN %s ELSE {table}.started_at END, "
                    f"attempts=CASE WHEN {table}.started_at <= %s THEN 1 ELSE {table}.attempts+1 END "
                    f"WHERE {table}.started_at <= %s OR {table}.attempts < %s",
                    ["l:" + digest[:62], now, cutoff, now, cutoff, cutoff, limit],
                )
                if cursor.rowcount != 1:
                    raise LoginLimitReached
        expired = list(window_model.objects.filter(key__startswith="l:", started_at__lte=cutoff)
                       .values_list("key", flat=True)[:100])
        if expired:
            window_model.objects.filter(key__in=expired, started_at__lte=cutoff).delete()
    except LoginLimitReached:
        return HttpResponse("Too many attempts. Please try again later.", status=429)
    except OperationalError:
        return HttpResponse("Authentication is temporarily busy. Please try again.", status=503)
    return None
