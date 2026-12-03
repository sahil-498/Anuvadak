"""
Generic ProtectedError tests for generated projects.
Ensures that attempting to delete a parent record with existing child
foreign-key references catches ProtectedError, shows messages.error,
and redirects to the parent detail view.
"""
from __future__ import annotations

import datetime
from itertools import count
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.registry import ENTITY_REGISTRY, get_entity
from core import models as m

_dummy_numbers = count(1)


def _make_dummy_instance(model_cls, **overrides):
    fields_dict = {}
    for f in model_cls._meta.fields:
        if f.name in ("id", "pk") or f.name in overrides:
            continue
        if not f.blank and not f.null and not f.has_default():
            if f.is_relation:
                rel_instance = _make_dummy_instance(f.related_model)
                fields_dict[f.name] = rel_instance
            elif f.get_internal_type() == "CharField":
                if f.choices:
                    fields_dict[f.name] = f.choices[0][0]
                elif f.unique:
                    fields_dict[f.name] = f"test_{f.name}_{next(_dummy_numbers)}"[:f.max_length]
                else:
                    fields_dict[f.name] = f"test_{f.name}"
            elif f.get_internal_type() == "TextField":
                fields_dict[f.name] = "test longtext"
            elif f.get_internal_type() in ("IntegerField", "PositiveIntegerField"):
                fields_dict[f.name] = 1
            elif f.get_internal_type() == "DecimalField":
                fields_dict[f.name] = 1.0
            elif f.get_internal_type() == "DateField":
                fields_dict[f.name] = datetime.date.today()
            elif f.get_internal_type() == "DateTimeField":
                fields_dict[f.name] = timezone.now()
            elif f.get_internal_type() == "BooleanField":
                fields_dict[f.name] = False
    fields_dict.update(overrides)
    # Build a valid related record even when the spec requires a strict
    # comparison. Consecutive clock reads can have identical resolution.
    entity = next((item for item in ENTITY_REGISTRY if item.name == model_cls.__name__), None)
    for rule in entity.rules if entity else []:
        target, other = rule.get("field"), rule.get("other_field")
        if (rule.get("kind") != "compare" or target in overrides or
                target not in fields_dict or other not in fields_dict):
            continue
        reference = fields_dict[other]
        step = datetime.timedelta(days=1) if isinstance(reference, (datetime.date, datetime.datetime)) else 1
        operator = rule["operator"]
        fields_dict[target] = (reference + step if operator == "gt" else
                               reference - step if operator == "lt" else reference)
    return model_cls.objects.create(**fields_dict)


class ProtectedDeleteTests(TestCase):
    def setUp(self):
        self.superuser = User.objects.create_superuser(username="admin_prot_test", password="pw")

    def test_protected_delete_catches_error_and_redirects(self):
        for child_def in ENTITY_REGISTRY:
            for fdef in child_def.fields:
                if fdef.type == "foreignkey":
                    parent_def = get_entity(fdef.to)
                    if not parent_def:
                        continue
                    parent_model = getattr(m, parent_def.name)
                    child_model = getattr(m, child_def.name)

                    parent_obj = _make_dummy_instance(parent_model)
                    child_obj = _make_dummy_instance(child_model, **{fdef.name: parent_obj})

                    self.client.force_login(self.superuser)
                    delete_url = reverse(f"{parent_def.model_name}_delete", kwargs={"pk": parent_obj.pk})
                    response = self.client.post(delete_url, follow=True)

                    detail_url = reverse(f"{parent_def.model_name}_detail", kwargs={"pk": parent_obj.pk})
                    self.assertRedirects(response, detail_url)

                    # Parent must still exist
                    self.assertTrue(parent_model.objects.filter(pk=parent_obj.pk).exists())

                    # Error message must be shown
                    messages_list = list(response.context["messages"])
                    self.assertTrue(
                        any(msg.level_tag == "error" for msg in messages_list),
                        msg="Expected an error message when ProtectedError is caught",
                    )
                    return

        self.skipTest("No foreignkey relation found in ENTITY_REGISTRY")
