from django.contrib import admin
from web.models import DeploymentHelpRequest


@admin.register(DeploymentHelpRequest)
class DeploymentHelpRequestAdmin(admin.ModelAdmin):
    list_display = ('reference', 'status', 'owner', 'build', 'created_at', 'updated_at')
    list_filter = ('status', 'created_at')
    search_fields = ('reference', 'owner__username', 'reply_email')
    readonly_fields = ('reference', 'owner', 'build', 'request_key', 'reply_email', 'issue', 'platform', 'created_at', 'updated_at')
    fields = ('reference', 'status', 'owner', 'build', 'reply_email', 'platform', 'issue', 'request_key', 'created_at', 'updated_at')

    def has_add_permission(self, request):
        return False
