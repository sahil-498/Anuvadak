from django.urls import include, path
from django.contrib.auth.views import LogoutView
from django.contrib import admin
from django.views.generic import TemplateView
from web.auth import SignupView, ThrottledLoginView, VerifySignupView, ResendSignupView, google_connections, google_link, password_reset
from web import views
from web import terminal_views, job_views, health
from web.google_oauth import google_login, google_callback
from web import deployment_help, windows_runner

urlpatterns = [
    path('admin/', admin.site.urls),
    path('about/', TemplateView.as_view(template_name='web/information.html', extra_context={'page': 'about'}), name='about'),
    path('help/', TemplateView.as_view(template_name='web/information.html', extra_context={'page': 'help'}), name='help'),
    path('privacy/', TemplateView.as_view(template_name='web/information.html', extra_context={'page': 'privacy'}), name='privacy'),
    path('terms/', TemplateView.as_view(template_name='web/information.html', extra_context={'page': 'terms'}), name='terms'),
    path('health/live/', health.live, name='health_live'),
    path('health/ready/', health.ready, name='health_ready'),
    path("", TemplateView.as_view(template_name="web/marketing.html"), name="landing"),
    path("product/", TemplateView.as_view(template_name="web/marketing.html"), name="product"),
    path("workbench/readiness/", health.build_readiness, name="build_readiness"),
    path("workbench/", views.generator_home, name="home"),
    path("history/", views.history_view, name="history"),
    path("builds/<int:job_id>/", views.build_result_view, name="build_result"),
    path('deployment-help/', deployment_help.request_help, name='deployment_help'),
    path('deployment-help/<uuid:reference>/', deployment_help.request_detail, name='deployment_help_detail'),
    path("accounts/signup/", SignupView.as_view(), name="signup"),
    path('accounts/signup/verify/', VerifySignupView.as_view(), name='signup_verify'),
    path('accounts/signup/resend/', ResendSignupView.as_view(), name='signup_resend'),
    path('accounts/link-google/', google_link, name='link_google'),
    path('accounts/google/login/', google_login, name='google_login'),
    path('accounts/google/login/callback/', google_callback, name='google_callback'),
    path("accounts/login/", ThrottledLoginView.as_view(template_name="web/login.html"), name="login"),
    path("accounts/logout/", LogoutView.as_view(), name="logout"),
    path("accounts/password/reset/", password_reset, name="account_reset_password"),
    path('accounts/3rdparty/', google_connections),
    path('accounts/', include('allauth.urls')),
    path("generate/", job_views.prepare, name="generate_app"),
    path("drafts/<int:draft_id>/compare/", views.draft_comparison_view, name="draft_comparison"),
    path("drafts/<int:draft_id>/preview/", views.draft_preview_view, name="draft_preview"),
    path("drafts/<int:draft_id>/", views.draft_review_view, name="draft_review"),
    path("drafts/<int:draft_id>/build/", job_views.build, name="build_draft"),
    path("jobs/<int:job_id>/", job_views.detail, name="background_job"),
    path('internal/windows/claim/', windows_runner.claim),
    path('internal/windows/<int:pk>/source/', windows_runner.source),
    path('internal/windows/<int:pk>/finish/', windows_runner.finish),
    path("api/jobs/<int:job_id>/", job_views.status, name="background_job_status"),
    path("api/theme/<str:theme_name>/", views.theme_preview_api, name="theme_preview"),
    path("download/<int:job_id>/<str:file_type>/", views.download_package_view, name="download_package"),
    path("sql/", terminal_views.terminal_page, name="sql_terminal"),
    path("sql/query/", terminal_views.terminal_action, name="sql_query"),
]

handler400 = "web.errors.bad_request"
handler403 = "web.errors.permission_denied"
handler404 = "web.errors.page_not_found"
handler500 = "web.errors.server_error"
