"""Portal entry point for proxy header validation."""

from templates_src.config.hosted_auth.proxy import TrustedProxyMiddleware

__all__ = ["TrustedProxyMiddleware"]
