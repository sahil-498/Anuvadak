from __future__ import annotations

from datetime import datetime, timedelta, timezone
import ipaddress
from django.conf import settings
from django.http import HttpRequest
from django.db.models import Q

from web.models import GenerationRequest, SpecDraft


def get_client_ip(request: HttpRequest) -> str:
    """Only trusted proxy middleware may supply a forwarded address."""
    address = getattr(request, "trusted_client_ip", request.META.get("REMOTE_ADDR", "127.0.0.1"))
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return "unknown"
    return str(getattr(ip, "ipv4_mapped", None) or ip)


def check_rate_limit(request: HttpRequest) -> tuple[bool, int, int]:
    """
    Check if the current request is within the daily rate limit.
    Returns (is_allowed, remaining, limit).
    """
    limit = getattr(settings, "APPFORGE_IP_DAILY_LIMIT", 5)
    client_ip = get_client_ip(request)

    # Preserve completed legacy generations; count every new draft build
    # attempt, including pending/failed builds, at the work boundary.
    since = datetime.now(timezone.utc) - timedelta(days=1)
    count = GenerationRequest.objects.filter(
        client_ip=client_ip,
        created_at__gte=since,
    ).filter(Q(status="completed") | Q(draft__isnull=False, status__in=["pending", "failed"])).count()

    remaining = max(0, limit - count)
    return (count < limit, remaining, limit)


def check_preparation_rate_limit(request: HttpRequest, *, exclude_draft=None) -> tuple[bool, int, int]:
    """Separate preparation work budget under the same existing IP limit.

    Preparing the last allowed draft must still leave its build possible.
    Completed legacy generations and draft build attempts also gate preparation.
    """
    build_allowed, build_remaining, limit = check_rate_limit(request)
    since = datetime.now(timezone.utc) - timedelta(days=1)
    drafts = SpecDraft.objects.filter(client_ip=get_client_ip(request), created_at__gte=since)
    count = drafts.exclude(pk=exclude_draft).count()
    remaining = min(build_remaining, max(0, limit - count))
    return build_allowed and count < limit, remaining, limit
