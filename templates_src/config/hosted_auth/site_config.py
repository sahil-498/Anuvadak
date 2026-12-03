from django.contrib.admin.apps import AdminConfig


class HostedAdminConfig(AdminConfig):
    default_site = f"{__package__}.admin.HostedAdminSite"
