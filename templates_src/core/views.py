"""
core/views.py
=============
Generic class-based views driven entirely by the registry.

Views
-----
  SignupView          – POST /accounts/signup/
  DashboardView       – GET  /
  EntityListView      – GET  /<entity>/
  EntityDetailView    – GET  /<entity>/<pk>/
  EntityCreateView    – GET/POST  /<entity>/new/
  EntityUpdateView    – GET/POST  /<entity>/<pk>/edit/
  EntityDeleteView    – GET/POST  /<entity>/<pk>/delete/

Permission mixin
----------------
EntityPermissionMixin checks that the logged-in user belongs to at least
one role that has the required CRUD letter for the entity.  Superusers
always pass.
"""
from __future__ import annotations

from django.contrib.auth import login
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.db.models import Q, Model, ProtectedError, F
from django.db import transaction, OperationalError, IntegrityError, DataError, connection
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
)
from django.contrib import messages

from .forms import FORM_REGISTRY, SignupForm
from .registry import ENTITY_REGISTRY, EntityDef, get_entity, user_viewable_entities
from . import models as m
from .business import (allowed_transitions, claim_collection_parents, claim_unstarted_for_delete, collection_parent_filters, has_entity_permission, has_interactive_permission, scoped_queryset,
                       transition, visible_related, visible_related_many)
from .calculations import calculation_values, calculation_values_many

PAGE_SIZE = 20


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_model(entity_name: str) -> type[Model]:
    return getattr(m, entity_name)


def _user_has_perm(user, entity: EntityDef, letter: str) -> bool:
    """
    Return True if user can perform 'letter' (c/r/u/d) on the entity.
    Superusers always pass.
    """
    return not (entity.system_managed and letter in "cud") and has_entity_permission(user, entity, letter)


# ---------------------------------------------------------------------------
# Permission mixin
# ---------------------------------------------------------------------------

class EntityPermissionMixin(LoginRequiredMixin):
    """
    Mixin to be used on every entity view.  Subclasses must set:
      entity_name: str   – PascalCase entity name
      required_perm: str – one of 'c', 'r', 'u', 'd'
    """
    entity_name: str = ""
    required_perm: str = "r"
    interactive_record_write = False

    def get_queryset(self):
        return scoped_queryset(self.request.user, get_entity(self.entity_name), super().get_queryset())

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()

        entity = get_entity(self.entity_name)
        permission_check = has_interactive_permission if self.interactive_record_write else _user_has_perm
        if not permission_check(request.user, entity, self.required_perm):
            messages.error(request, "You don't have permission to do that.")
            return redirect("dashboard")
        try:
            if request.method != "POST":
                return super().dispatch(request, *args, **kwargs)
            # Invalid forms defer relationship lookups until rendering. Business
            # writes have their own atomic blocks and return redirects on success.
            response = super().dispatch(request, *args, **kwargs)
            if hasattr(response, "render"):
                response.render()
            return response
        except OperationalError as exc:
            code = getattr(exc.__cause__, "sqlite_errorcode", None)
            if (request.method != "POST" or connection.vendor != "sqlite" or
                    not isinstance(code, int) or code & 0xff not in (SQLITE_BUSY, SQLITE_LOCKED)):
                raise
            messages.error(request, "The database is busy. Refresh and try again.")
            return redirect(entity.list_url_name)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["entity"] = get_entity(self.entity_name)
        return ctx


# ---------------------------------------------------------------------------
# Signup
# ---------------------------------------------------------------------------

class SignupView(View):
    template_name = "registration/signup.html"

    def get(self, request):
        from django.shortcuts import render
        if request.user.is_authenticated:
            return redirect("dashboard")
        return render(request, self.template_name, {"form": SignupForm()})

    def post(self, request):
        from django.shortcuts import render
        form = SignupForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(request, "Account created. An admin will assign your role.")
            return redirect("dashboard")
        return render(request, self.template_name, {"form": form})


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

class DashboardView(LoginRequiredMixin, TemplateView):
    template_name = "core/dashboard.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        cards = []
        for entity in user_viewable_entities(user):
            model_cls = _get_model(entity.name)
            cards.append({
                "entity": entity,
                "count": scoped_queryset(user, entity, model_cls.objects.all()).count(),
            })
        ctx["cards"] = cards
        if user.is_superuser and cards and not any(card["count"] for card in cards):
            ctx["show_first_run"] = True
            ctx["starter_records"] = [
                card["entity"] for card in cards
                if _user_has_perm(user, card["entity"], "c") and not card["entity"].workflow
                and not any(field.type == "foreignkey" and field.required for field in card["entity"].fields)
            ]
        from .reports import available_reports
        ctx["reports"] = available_reports(user)
        return ctx


# ---------------------------------------------------------------------------
# Generic entity views
# ---------------------------------------------------------------------------

class EntityListView(EntityPermissionMixin, ListView):
    template_name = "core/entity_list.html"
    context_object_name = "object_list"
    required_perm = "r"
    paginate_by = PAGE_SIZE

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.entity_name = kwargs["entity_name"]
        self._entity = get_entity(self.entity_name)
        self.model = _get_model(self.entity_name)

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get("q", "").strip()
        if q:
            text_fields = self._entity.text_fields
            if text_fields:
                query = Q()
                for fdef in text_fields:
                    query |= Q(**{f"{fdef.name}__icontains": q})
                qs = qs.filter(query)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["search_query"] = self.request.GET.get("q", "")
        ctx["can_create"] = _user_has_perm(self.request.user, self._entity, "c")
        ctx["table_column_count"] = len(self._entity.fields) + len(self._entity.calculations) + 1
        objects = list(ctx["object_list"])
        related = visible_related_many(self.request.user, self._entity, objects)
        calculated = calculation_values_many(self.request.user, self._entity, objects)
        ctx["rows"] = [
            (obj, [(f, related[f.name].get(getattr(obj, f.name + '_id')) if f.type == "foreignkey"
                    else getattr(obj, f.name, None)) for f in self._entity.fields],
             calculated[obj.pk])
            for obj in objects
        ]
        return ctx


class EntityDetailView(EntityPermissionMixin, DetailView):
    template_name = "core/entity_detail.html"
    required_perm = "r"

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.entity_name = kwargs["entity_name"]
        self._entity = get_entity(self.entity_name)
        self.model = _get_model(self.entity_name)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        # Build a list of (label, value) pairs for the template
        obj = self.object
        entity = self._entity
        fields_data = []
        for fdef in entity.fields:
            value = (visible_related(self.request.user, fdef, obj) if fdef.type == "foreignkey"
                     else getattr(obj, fdef.name, None))
            if fdef.type == "foreignkey" and value is not None:
                value = str(value)
            elif fdef.type == "boolean":
                value = "Yes" if value else "No"
            fields_data.append((fdef.label, value))
        ctx["fields_data"] = fields_data
        ctx["calculation_values"] = calculation_values(self.request.user, entity, obj)
        ctx["workflow_label"] = next((f.label for f in entity.fields if entity.workflow and f.name == entity.workflow["field"]), None)
        ctx["related_navigation"] = [
            (related, field.label)
            for related in ENTITY_REGISTRY if has_entity_permission(self.request.user, related, "r")
            for field in related.fields if field.type == "foreignkey" and field.to == entity.name
        ]
        # Only declared workflow collections are shown here.  Never expand a
        # child record that the caller cannot read, and bound the result.
        collections = []
        seen = set()
        for action in (entity.workflow or {}).get("transitions", []):
            for effect in action.get("effects", []):
                if effect["kind"] not in {"adjust_related_each", "adjust_collection_ledger"}:
                    continue
                key = (effect["entity"], effect["via"])
                if key in seen:
                    continue
                seen.add(key)
                child = get_entity(key[0])
                if not has_entity_permission(self.request.user, child, "r"):
                    continue
                model = _get_model(child.name)
                rows = list(scoped_queryset(self.request.user, child, model.objects.all()).filter(
                    **{key[1] + "_id": obj.pk})[:21])
                displayed = rows[:20]
                related = visible_related_many(self.request.user, child, displayed)
                calculations = calculation_values_many(self.request.user, child, displayed)
                items = [{"object": row, "fields": [
                    (f.label, related[f.name].get(getattr(row, f.name + "_id")) if f.type == "foreignkey"
                     else getattr(row, f.name, None)) for f in child.fields],
                    "calculations": calculations[row.pk]} for row in displayed]
                collections.append({"entity": child, "field": key[1], "rows": items,
                    "more": len(rows) > 20,
                    "can_add": (not obj.appforge_started and
                                getattr(obj, entity.workflow["field"]) == entity.workflow["initial"] and
                                _user_has_perm(self.request.user, child, "c"))})
        ctx["related_collections"] = collections
        allocation_navigation = []
        roles = set(self.request.user.groups.values_list("name", flat=True))
        for candidate in ENTITY_REGISTRY:
            if not candidate.workflow or not _user_has_perm(self.request.user, candidate, "c"):
                continue
            for action in candidate.workflow["transitions"]:
                if not has_entity_permission(self.request.user, candidate, action.get("permission", "u")):
                    continue
                if not self.request.user.is_superuser and not roles.intersection(action["roles"]):
                    continue
                for effect in action.get("effects", []):
                    if effect["kind"] != "guard_allocation":
                        continue
                    for option in effect["documents"]:
                        definition = next(f for f in candidate.fields if f.name == option["relation"])
                        if (definition.to == entity.name and entity.workflow and
                                getattr(obj, entity.workflow["field"]) in option["states"]):
                            allocation_navigation.append((candidate, option["relation"]))
        ctx["allocation_navigation"] = allocation_navigation
        locked = bool(entity.workflow and entity.workflow.get("lock_after_start") and obj.appforge_started)
        ctx["can_edit"] = not locked and _user_has_perm(self.request.user, entity, "u")
        ctx["can_delete"] = not locked and _user_has_perm(self.request.user, entity, "d")
        ctx["transitions"] = allowed_transitions(self.request.user, entity, obj)
        return ctx


class EntityCreateView(EntityPermissionMixin, CreateView):
    template_name = "core/entity_form.html"
    required_perm = "c"

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.entity_name = kwargs["entity_name"]
        self._entity = get_entity(self.entity_name)
        self.model = _get_model(self.entity_name)
        self.form_class = FORM_REGISTRY[self.entity_name]

    def get_success_url(self):
        name = self.request.GET.get("parent_field")
        parent_id = self.request.GET.get("parent_id")
        field = next((f for f in self._entity.fields if f.name == name and f.type == "foreignkey"), None)
        if field and parent_id:
            parent = get_entity(field.to)
            is_collection = any(
                effect["kind"] in {"adjust_related_each", "adjust_collection_ledger"}
                and effect["entity"] == self._entity.name and effect["via"] == name
                for action in (parent.workflow or {}).get("transitions", [])
                for effect in action.get("effects", [])
            )
            if is_collection:
                return reverse_lazy(parent.detail_url_name, kwargs={"pk": parent_id})
            return reverse_lazy(self._entity.detail_url_name, kwargs={"pk": self.object.pk})
        return reverse_lazy(self._entity.list_url_name)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        if self._entity.ownership:
            kwargs["instance"] = self.model(appforge_owner=self.request.user)
        return kwargs

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        name = self.request.GET.get("parent_field")
        parent_id = self.request.GET.get("parent_id")
        if name is None and parent_id is None:
            return form
        from django.http import Http404
        definition = next((f for f in self._entity.fields if f.name == name and f.type == "foreignkey"), None)
        if (definition is None or not parent_id or len(parent_id) > 19 or
                not parent_id.isascii() or not parent_id.isdecimal() or int(parent_id) > 2**63 - 1):
            raise Http404
        parent = get_entity(definition.to)
        valid = parent.workflow and any(
            effect["kind"] in {"adjust_related_each", "adjust_collection_ledger"} and effect["entity"] == self._entity.name and effect["via"] == name
            for action in parent.workflow["transitions"] for effect in action.get("effects", []))
        allocation_options = [option for action in (self._entity.workflow or {}).get("transitions", [])
                              for effect in action.get("effects", []) if effect["kind"] == "guard_allocation"
                              for option in effect["documents"] if option["relation"] == name]
        valid = valid or bool(allocation_options)
        if not valid or not has_entity_permission(self.request.user, parent, "r"):
            raise Http404
        parent_obj = get_object_or_404(scoped_queryset(self.request.user, parent, _get_model(parent.name).objects.all()), pk=parent_id)
        if allocation_options and not any(getattr(parent_obj, parent.workflow["field"]) in option["states"]
                                          for option in allocation_options):
            raise Http404
        form.fields[name].initial = parent_obj.pk
        form.fields[name].disabled = True
        return form

    def form_valid(self, form):
        try:
            with transaction.atomic():
                claim_collection_parents(self.request.user, None, form.instance)
                response = super().form_valid(form)
        except ValidationError as exc:
            form.add_error(None, "; ".join(exc.messages) if isinstance(exc, ValidationError)
                           else "The record changed. Refresh the page and try again.")
            return self.form_invalid(form)
        messages.success(self.request, f"{self._entity.verbose_name} created successfully.")
        return response


class EntityUpdateView(EntityPermissionMixin, UpdateView):
    interactive_record_write = True
    template_name = "core/entity_form.html"
    required_perm = "u"

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.entity_name = kwargs["entity_name"]
        self._entity = get_entity(self.entity_name)
        self.model = _get_model(self.entity_name)
        self.form_class = FORM_REGISTRY[self.entity_name]

    def get_queryset(self):
        queryset = super().get_queryset()
        if self._entity.workflow and self._entity.workflow.get("lock_after_start"):
            queryset = queryset.filter(appforge_started=False)
        return queryset

    def get_success_url(self):
        return reverse_lazy(
            self._entity.detail_url_name,
            kwargs={"pk": self.object.pk},
        )

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        try:
            with transaction.atomic():
                before = self.get_queryset().filter(pk=self.object.pk).first()
                if before is None:
                    raise ValidationError("The record changed. Refresh the page and try again.")
                claim_collection_parents(self.request.user, before, form.instance)
                parent_filters = collection_parent_filters(before)
                if self._entity.workflow or parent_filters:
                    # Never write a stale form's state back over a transition.
                    values = {name: form.cleaned_data[name] for name in form.fields}
                    queryset = self.get_queryset().filter(pk=self.object.pk, **parent_filters)
                    if self._entity.workflow:
                        values["appforge_revision"] = F("appforge_revision") + 1
                        queryset = queryset.filter(appforge_revision=self.object.appforge_revision)
                        if self._entity.workflow.get("lock_after_start"):
                            queryset = queryset.filter(appforge_started=False)
                    updated = queryset.update(**values)
                    if not updated:
                        raise ValidationError("The record changed. Refresh the page and try again.")
                    response = redirect(self.get_success_url())
                else:
                    response = super().form_valid(form)
        except ValidationError as exc:
            form.add_error(None, "; ".join(exc.messages) if isinstance(exc, ValidationError)
                           else "The record changed. Refresh the page and try again.")
            return self.form_invalid(form)
        messages.success(self.request, f"{self._entity.verbose_name} updated successfully.")
        return response


class EntityTransitionView(EntityPermissionMixin, View):
    required_perm = "u"

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.entity_name = kwargs["entity_name"]
        self._entity = get_entity(self.entity_name)
        self.model = _get_model(self.entity_name)
        action = next((item for item in (self._entity.workflow or {}).get("transitions", [])
                       if item["name"] == kwargs.get("action")), None)
        self.required_perm = action.get("permission", "u") if action and not self._entity.system_managed else "u"

    def post(self, request, *args, **kwargs):
        try:
            obj = get_object_or_404(scoped_queryset(request.user, self._entity, self.model.objects.all()), pk=kwargs["pk"])
            revision = int(request.POST.get("revision", ""))
            if revision < 0:
                raise ValueError
            transition(request.user, self._entity, obj, kwargs["action"], revision)
        except (ValueError, ValidationError, IntegrityError, DataError, OverflowError) as exc:
            message = "; ".join(exc.messages) if isinstance(exc, ValidationError) else "The action could not be completed. Refresh and try again."
            messages.error(request, message)
        else:
            messages.success(request, "Action completed.")
        return redirect(self._entity.detail_url_name, pk=kwargs["pk"])


class EntityDeleteView(EntityPermissionMixin, DeleteView):
    interactive_record_write = True
    template_name = "core/entity_confirm_delete.html"
    required_perm = "d"

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.entity_name = kwargs["entity_name"]
        self._entity = get_entity(self.entity_name)
        self.model = _get_model(self.entity_name)

    def get_queryset(self):
        queryset = super().get_queryset()
        if self._entity.workflow and self._entity.workflow.get("lock_after_start"):
            queryset = queryset.filter(appforge_started=False)
        return queryset

    def get_success_url(self):
        return reverse_lazy(self._entity.list_url_name)

    def form_valid(self, form):
        try:
            with transaction.atomic():
                claim_collection_parents(self.request.user, self.object, None)
                claim_unstarted_for_delete(self.request.user, self._entity, self.object)
                if not self.get_queryset().filter(pk=self.object.pk, **collection_parent_filters(self.object)).exists():
                    raise ValidationError("The record changed. Refresh the page and try again.")
                response = super().form_valid(form)
            messages.success(self.request, f"{self._entity.verbose_name} deleted.")
            return response
        except ValidationError as exc:
            message = "; ".join(exc.messages) if isinstance(exc, ValidationError) else "The record changed. Refresh and try again."
            messages.error(self.request, message)
            return redirect(self._entity.detail_url_name, pk=self.object.pk)
        except ProtectedError:
            messages.error(
                self.request,
                f"Cannot delete this {self._entity.verbose_name} because other records depend on it.",
            )
            return redirect(
                self._entity.detail_url_name,
                pk=self.object.pk,
            )
