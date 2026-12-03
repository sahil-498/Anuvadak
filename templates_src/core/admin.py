"""Admin uses the same role, ownership and rule policy as generated views."""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin, GroupAdmin
from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.db import OperationalError, connection, router, transaction
from django.db.models import F
from django.http import HttpResponse
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED

from .business import claim_collection_parents, claim_unstarted_for_delete, collection_parent_filters, has_entity_permission, has_interactive_permission, scoped_queryset
from .registry import APP_NAME, ENTITY_REGISTRY, ROLE_LIST, get_entity
from . import models as m


def _admin_write_with_retry(request, action):
    """Return an actionable response only for a SQLite writer lock."""
    try:
        if request.method != "POST":
            return action()
        # Include deferred form/query rendering and admin logs in the same
        # transaction, so a failed response cannot leave a partial write.
        with transaction.atomic():
            response = action()
            if hasattr(response, "render"):
                response.render()
            return response
    except OperationalError as exc:
        code = getattr(exc.__cause__, "sqlite_errorcode", None)
        if (request.method != "POST" or connection.vendor != "sqlite" or
                not isinstance(code, int) or code & 0xff not in (SQLITE_BUSY, SQLITE_LOCKED)):
            raise
        return HttpResponse("The database is busy. Refresh and try again.",
                            status=503, content_type="text/plain")


class ScopedEntityAdmin(admin.ModelAdmin):
    entity = None

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        return _admin_write_with_retry(request, lambda: super(ScopedEntityAdmin, self).changeform_view(
            request, object_id, form_url, extra_context))

    def delete_view(self, request, object_id, extra_context=None):
        return _admin_write_with_retry(request, lambda: super(ScopedEntityAdmin, self).delete_view(
            request, object_id, extra_context))

    def changelist_view(self, request, extra_context=None):
        def run():
            if request.method == "POST" and request.POST.get("action") == "delete_selected" and request.POST.get("post"):
                # Django writes admin logs before delete_queryset; keep those
                # logs and the collection claims in the same transaction.
                with transaction.atomic(using=router.db_for_write(self.model)):
                    return super(ScopedEntityAdmin, self).changelist_view(request, extra_context)
            return super(ScopedEntityAdmin, self).changelist_view(request, extra_context)
        return _admin_write_with_retry(request, run)

    def get_queryset(self, request):
        return scoped_queryset(request.user, self.entity, super().get_queryset(request))

    def _allowed(self, request, obj, letter):
        if (obj is not None and letter in "ud" and self.entity.workflow and
                self.entity.workflow.get("lock_after_start") and obj.appforge_started):
            return False
        if not has_interactive_permission(request.user, self.entity, letter):
            return False
        return obj is None or self.get_queryset(request).filter(pk=obj.pk).exists()

    def has_view_permission(self, request, obj=None):
        return self._allowed(request, obj, "r")

    def has_add_permission(self, request):
        return self._allowed(request, None, "c")

    def has_change_permission(self, request, obj=None):
        return self._allowed(request, obj, "u")

    def has_delete_permission(self, request, obj=None):
        return self._allowed(request, obj, "d")

    def get_deleted_objects(self, objs, request):
        deleted, counts, missing, protected = super().get_deleted_objects(objs, request)
        if request.user.is_superuser:
            return deleted, counts, missing, protected
        # Django's deletion collector can include names of protected related
        # records outside this user's scope. Do not display their identities.
        return (["Selected records"], {"Records": len(objs)}, missing,
                ["Related records"] if protected else [])

    def get_exclude(self, request, obj=None):
        excluded = list(super().get_exclude(request, obj) or [])
        if self.entity.ownership:
            excluded.append("appforge_owner")
        if self.entity.account_binding and not request.user.is_superuser:
            excluded.append("appforge_account")
        if self.entity.workflow:
            excluded.append(self.entity.workflow["field"])
        return excluded

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        definition = next((f for f in self.entity.fields if f.name == db_field.name and f.type == "foreignkey"), None)
        if definition:
            target = get_entity(definition.to)
            qs = db_field.remote_field.model.objects.all()
            kwargs["queryset"] = scoped_queryset(request.user, target, qs) if has_entity_permission(request.user, target, "r") else qs.none()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        with transaction.atomic():
            before = self.get_queryset(request).get(pk=obj.pk) if change else None
            try:
                claim_collection_parents(request.user, before, obj)
            except ValidationError as exc:
                raise PermissionDenied("The related record has started; reload before editing.") from exc
            if not change and self.entity.ownership:
                obj.appforge_owner = request.user
            parent_filters = collection_parent_filters(before) if change else {}
            if change and (self.entity.workflow or parent_filters):
                values = {name: form.cleaned_data[name] for name in form.fields}
                queryset = self.get_queryset(request).filter(pk=obj.pk, **parent_filters)
                if self.entity.workflow:
                    values["appforge_revision"] = F("appforge_revision") + 1
                    queryset = queryset.filter(appforge_revision=obj.appforge_revision)
                    if self.entity.workflow.get("lock_after_start"):
                        queryset = queryset.filter(appforge_started=False)
                updated = queryset.update(**values)
                if not updated:
                    raise PermissionDenied("The record changed; reload it before editing.")
                return
            super().save_model(request, obj, form, change)

    def delete_model(self, request, obj):
        with transaction.atomic():
            try:
                claim_collection_parents(request.user, obj, None)
                claim_unstarted_for_delete(request.user, self.entity, obj)
                if not self.get_queryset(request).filter(pk=obj.pk, **collection_parent_filters(obj)).exists():
                    raise ValidationError("The record changed.")
            except ValidationError as exc:
                raise PermissionDenied("The related record has started; reload before deleting.") from exc
            super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        with transaction.atomic():
            try:
                for obj in queryset.order_by("pk"):
                    claim_collection_parents(request.user, obj, None)
                    claim_unstarted_for_delete(request.user, self.entity, obj)
                    if not self.get_queryset(request).filter(pk=obj.pk, **collection_parent_filters(obj)).exists():
                        raise ValidationError("The record changed.")
            except ValidationError as exc:
                raise PermissionDenied("A related record has started; nothing was deleted.") from exc
            super().delete_queryset(request, queryset)


class AdministratorUserAdmin(UserAdmin):
    """Only superusers administer accounts; assign only declared application roles."""

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    has_add_permission = lambda self, request: request.user.is_active and request.user.is_superuser
    has_change_permission = has_view_permission
    has_delete_permission = has_view_permission

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "groups":
            kwargs["queryset"] = Group.objects.filter(name__in=ROLE_LIST)
        return super().formfield_for_manytomany(db_field, request, **kwargs)


class ApplicationGroupAdmin(GroupAdmin):
    """Role definitions come from the spec and setup_roles, not the admin UI."""

    def get_queryset(self, request):
        return super().get_queryset(request).filter(name__in=ROLE_LIST)

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.unregister(User)
admin.site.unregister(Group)
admin.site.register(User, AdministratorUserAdmin)
admin.site.register(Group, ApplicationGroupAdmin)
admin.site.site_header = f"{APP_NAME} administration"
admin.site.site_title = f"{APP_NAME} administration"
admin.site.index_title = "Administration"
admin.site.index_template = "admin/appforge_index.html"


for entity in ENTITY_REGISTRY:
    model_cls = getattr(m, entity.name)
    admin_cls = type(f"{entity.name}Admin", (ScopedEntityAdmin,), {"entity": entity})
    admin.site.register(model_cls, admin_cls)
