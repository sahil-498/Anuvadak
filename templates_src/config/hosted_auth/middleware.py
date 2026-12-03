from django.apps import apps
from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.utils.cache import add_never_cache_headers

from .throttle import limit_login


class HostedLoginProtection:
    def __init__(self, get_response):
        self.get_response = get_response
        self.window_model = apps.get_model(settings.APPFORGE_LOGIN_WINDOW_MODEL)

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        name = request.resolver_match.view_name
        user = request.user
        if name not in {"admin:login", "admin:logout", "logout"} and (
            user.is_authenticated and (user.is_staff or user.is_superuser) and not user.is_verified()
        ):
            response = redirect_to_login(request.get_full_path(), "admin:login")
            add_never_cache_headers(response)
            return response

        if request.method == "POST" and name in settings.APPFORGE_THROTTLED_LOGIN_VIEWS:
            return limit_login(
                request, self.window_model, accepts_email=settings.APPFORGE_LOGIN_ACCEPTS_EMAIL,
            )
        return None
