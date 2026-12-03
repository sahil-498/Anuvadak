"""Root URL configuration for the LibraryManager project."""
from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.http import Http404
from django.urls import include, path

from core.views import SignupView


class LoginView(auth_views.LoginView):
    def get_context_data(self, **kwargs):
        return super().get_context_data(
            password_reset_enabled=getattr(settings, "APPFORGE_PASSWORD_RESET_ENABLED", True),
            **kwargs,
        )


class PasswordResetView(auth_views.PasswordResetView):
    def dispatch(self, request, *args, **kwargs):
        if not getattr(settings, "APPFORGE_PASSWORD_RESET_ENABLED", True):
            raise Http404
        return super().dispatch(request, *args, **kwargs)


urlpatterns = [
    # Django admin
    path("admin/", admin.site.urls),

    # Auth views (login, logout, password-reset flow)
    path(
        "accounts/login/",
        LoginView.as_view(template_name="registration/login.html"),
        name="login",
    ),
    path(
        "accounts/logout/",
        auth_views.LogoutView.as_view(),
        name="logout",
    ),
    path(
        "accounts/signup/",
        SignupView.as_view(),
        name="signup",
    ),
    path(
        "accounts/password-reset/",
        PasswordResetView.as_view(
            template_name="registration/password_reset_form.html",
            email_template_name="registration/password_reset_email.txt",
            subject_template_name="registration/password_reset_subject.txt",
        ),
        name="password_reset",
    ),
    path(
        "accounts/password-reset/done/",
        auth_views.PasswordResetDoneView.as_view(
            template_name="registration/password_reset_done.html"
        ),
        name="password_reset_done",
    ),
    path(
        "accounts/reset/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="registration/password_reset_confirm.html"
        ),
        name="password_reset_confirm",
    ),
    path(
        "accounts/reset/done/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="registration/password_reset_complete.html"
        ),
        name="password_reset_complete",
    ),

    # Core app (dashboard + entity CRUD)
    path("", include("core.urls")),
]
