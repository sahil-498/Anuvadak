import ipaddress

from django.conf import settings


class TrustedProxyMiddleware:
    """Use only a single, proxy-overwritten scheme and client address."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.trusted = frozenset(settings.TRUSTED_PROXY_IPS)

    def __call__(self, request):
        try:
            peer = str(ipaddress.ip_address(request.META.get("REMOTE_ADDR", "")))
        except ValueError:
            peer = None
        forwarded = request.META.pop("HTTP_X_FORWARDED_FOR", "")
        if peer in self.trusted and forwarded and "%" not in forwarded:
            try:
                request.trusted_client_ip = str(ipaddress.ip_address(forwarded.strip()))
            except ValueError:
                pass
        if peer not in self.trusted or request.META.get("HTTP_X_FORWARDED_PROTO") not in {"http", "https"}:
            request.META.pop("HTTP_X_FORWARDED_PROTO", None)
        return self.get_response(request)
