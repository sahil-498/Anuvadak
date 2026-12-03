"""
core/forms.py
=============
Model forms generated from the registry.  The form class for each entity
is built once at module load time using modelform_factory so the registry
remains the only place that knows about entity fields.
"""
from __future__ import annotations

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .registry import ENTITY_REGISTRY, FieldDef
from . import models as m


# ---------------------------------------------------------------------------
# Helper: map FieldDef → form widget overrides
# ---------------------------------------------------------------------------

def _widget_for(fdef: FieldDef) -> forms.Widget | None:
    if fdef.type == "longtext":
        return forms.Textarea(attrs={"rows": 4})
    if fdef.type == "date":
        return forms.DateInput(attrs={"type": "date"})
    if fdef.type == "datetime":
        return forms.DateTimeInput(attrs={"type": "datetime-local"})
    return None


def _build_form(entity_name: str) -> type[forms.ModelForm]:
    """Dynamically build a ModelForm for the given entity name."""
    model_cls = getattr(m, entity_name)
    entity_def = next(e for e in ENTITY_REGISTRY if e.name == entity_name)

    field_names = [f.name for f in entity_def.fields]
    widgets = {}
    for fdef in entity_def.fields:
        w = _widget_for(fdef)
        if w is not None:
            widgets[fdef.name] = w

    meta_class = type(
        "Meta",
        (),
        {
            "model": model_cls,
            "fields": field_names,
            "widgets": widgets,
        },
    )
    return type(f"{entity_name}Form", (forms.ModelForm,), {"Meta": meta_class})


# ---------------------------------------------------------------------------
# Build and export one form class per entity
# ---------------------------------------------------------------------------

AuthorForm = _build_form("Author")
BookForm = _build_form("Book")
MemberForm = _build_form("Member")
LoanForm = _build_form("Loan")

# Registry map: entity name → form class (used by generic views)
FORM_REGISTRY: dict[str, type[forms.ModelForm]] = {
    entity.name: _build_form(entity.name)
    for entity in ENTITY_REGISTRY
}


# ---------------------------------------------------------------------------
# Signup form
# ---------------------------------------------------------------------------

class SignupForm(UserCreationForm):
    email = forms.EmailField(required=False, help_text="Optional.")

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email", "password1", "password2")
