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
from django.db.models import Q, Model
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
    if user.is_superuser:
        return True
    user_roles = [g.name for g in user.groups.all()]
    return any(
        letter in entity.permissions.get(role, "")
        for role in user_roles
    )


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

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        # LoginRequiredMixin may have already redirected
        if not request.user.is_authenticated:
            return response

        entity = get_entity(self.entity_name)
        if not _user_has_perm(request.user, entity, self.required_perm):
            messages.error(request, "You don't have permission to do that.")
            return redirect("dashboard")
        return response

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
                "count": model_cls.objects.count(),
            })
        ctx["cards"] = cards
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
        qs = self.model.objects.all()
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
            value = getattr(obj, fdef.name, None)
            if fdef.type == "foreignkey" and value is not None:
                value = str(value)
            elif fdef.type == "boolean":
                value = "Yes" if value else "No"
            fields_data.append((fdef.label, value))
        ctx["fields_data"] = fields_data
        ctx["can_edit"] = _user_has_perm(self.request.user, entity, "u")
        ctx["can_delete"] = _user_has_perm(self.request.user, entity, "d")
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
        return reverse_lazy(self._entity.list_url_name)

    def form_valid(self, form):
        messages.success(self.request, f"{self._entity.verbose_name} created successfully.")
        return super().form_valid(form)


class EntityUpdateView(EntityPermissionMixin, UpdateView):
    template_name = "core/entity_form.html"
    required_perm = "u"

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.entity_name = kwargs["entity_name"]
        self._entity = get_entity(self.entity_name)
        self.model = _get_model(self.entity_name)
        self.form_class = FORM_REGISTRY[self.entity_name]

    def get_success_url(self):
        return reverse_lazy(
            self._entity.detail_url_name,
            kwargs={"pk": self.object.pk},
        )

    def form_valid(self, form):
        messages.success(self.request, f"{self._entity.verbose_name} updated successfully.")
        return super().form_valid(form)


class EntityDeleteView(EntityPermissionMixin, DeleteView):
    template_name = "core/entity_confirm_delete.html"
    required_perm = "d"

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.entity_name = kwargs["entity_name"]
        self._entity = get_entity(self.entity_name)
        self.model = _get_model(self.entity_name)

    def get_success_url(self):
        return reverse_lazy(self._entity.list_url_name)

    def form_valid(self, form):
        messages.success(self.request, f"{self._entity.verbose_name} deleted.")
        return super().form_valid(form)
