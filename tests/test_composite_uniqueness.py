"""Validate and exercise composite constraints in actual generated projects."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from generator.db_design import describe_design
from generator import generate
from generator.spec_schema import AppSpec


def sample():
    return {"app_name": "Junctions", "theme": "forest", "roles": ["staff"], "entities": [
        {"name": "Product", "fields": [{"name": "name", "type": "text", "required": True}], "permissions": {"staff": "crud"}},
        {"name": "Site", "fields": [{"name": "name", "type": "text", "required": True}], "permissions": {"staff": "crud"}},
        {"name": "Balance", "fields": [
            {"name": "product", "type": "foreignkey", "to": "Product", "required": True},
            {"name": "site", "type": "foreignkey", "to": "Site", "required": True}],
         "permissions": {"staff": "crud"}, "unique_together": [["product", "site"]]}]}


@pytest.mark.parametrize("groups", [
    [["product"]], [["product", "product"]], [["product", "missing"]],
    [["product", "site"], ["site", "product"]],
])
def test_invalid_composite_constraints_are_rejected(groups):
    data = sample()
    data["entities"][-1]["unique_together"] = groups
    with pytest.raises(ValidationError):
        AppSpec.model_validate(data)


def test_optional_composite_field_is_rejected():
    data = sample()
    data["entities"][-1]["fields"][0]["required"] = False
    with pytest.raises(ValidationError):
        AppSpec.model_validate(data)


def test_constraint_projection_and_database_enforcement(tmp_path):
    spec = AppSpec.model_validate(sample())
    table = next(t for t in describe_design(spec)["tables"] if t["label"] == "Balance")
    assert table["unique_together"] == [["product_id", "site_id"]]
    project = generate.generate_project(spec, tmp_path / "project", base_dir=tmp_path)
    script = '''from django.db import IntegrityError, transaction
from core.models import Product, Site, Balance
p = Product.objects.create(name="One")
a = Site.objects.create(name="A")
b = Site.objects.create(name="B")
Balance.objects.create(product=p, site=a)
Balance.objects.create(product=p, site=b)
try:
    with transaction.atomic(): Balance.objects.create(product=p, site=a)
except IntegrityError: pass
else: raise AssertionError("duplicate balance accepted")
'''
    for command in (["migrate", "--noinput"], ["shell", "-c", script]):
        result = subprocess.run([sys.executable, "manage.py", *command], cwd=project,
                                env=generate._generated_project_env(), text=True, capture_output=True, timeout=90)
        assert result.returncode == 0, result.stdout + result.stderr


def test_provider_finalization_preserves_constraint():
    from generator.llm import _finalize_spec

    spec = _finalize_spec(sample(), "forest")
    assert spec.entities[-1].unique_together == [["product", "site"]]


def exclusive_sample():
    data = sample()
    data["entities"].append({"name": "Allocation", "fields": [
        {"name": "product", "type": "foreignkey", "to": "Product"},
        {"name": "site", "type": "foreignkey", "to": "Site"}],
        "permissions": {"staff": "crud"}, "exactly_one": [["product", "site"]]})
    return data


@pytest.mark.parametrize("change", [
    lambda e: e.update(exactly_one=[["product"]]),
    lambda e: e.update(exactly_one=[["product", "product"]]),
    lambda e: e.update(exactly_one=[["product", "absent"]]),
    lambda e: e.update(exactly_one=[["product", "site"], ["site", "product"]]),
    lambda e: e["fields"][0].update(required=True),
    lambda e: e["fields"][0].update(type="text", to=None),
])
def test_invalid_exclusive_constraints_are_rejected(change):
    data = exclusive_sample()
    change(data["entities"][-1])
    with pytest.raises(ValidationError):
        AppSpec.model_validate(data)


def test_exclusive_relationships_in_database_and_finalization(tmp_path):
    from generator.llm import _finalize_spec

    spec = _finalize_spec(exclusive_sample(), "forest")
    assert spec.entities[-1].exactly_one == [["product", "site"]]
    table = next(t for t in describe_design(spec)["tables"] if t["label"] == "Allocation")
    assert table["exactly_one"] == [["product_id", "site_id"]]
    project = generate.generate_project(spec, tmp_path / "project", base_dir=tmp_path)
    script = '''from django.db import IntegrityError, transaction
from core.models import Product, Site, Allocation
p = Product.objects.create(name="One")
s = Site.objects.create(name="A")
Allocation.objects.create(product=p)
Allocation.objects.create(site=s)
for values in ({}, {"product": p, "site": s}):
    try:
        with transaction.atomic(): Allocation.objects.create(**values)
    except IntegrityError: pass
    else: raise AssertionError("invalid exclusive relation accepted")
'''
    for command in (["migrate", "--noinput"], ["shell", "-c", script]):
        result = subprocess.run([sys.executable, "manage.py", *command], cwd=project,
                                env=generate._generated_project_env(), text=True, capture_output=True, timeout=90)
        assert result.returncode == 0, result.stdout + result.stderr


def test_managed_records_only_written_by_authorized_effects(tmp_path):
    from generator.llm import _finalize_spec

    root = Path(__file__).resolve().parent.parent
    data = json.loads((root / "examples/library_circulation.json").read_text(encoding="utf-8"))
    data["entities"][-1]["system_managed"] = True
    data["entities"][1]["workflow"]["lock_after_start"] = True
    spec = _finalize_spec(data, "forest")
    assert spec.entities[-1].system_managed is True
    table = next(t for t in describe_design(spec)["tables"] if t["label"] == "CirculationEvent")
    assert table["system_managed"] is True
    bad = exclusive_sample()
    bad["entities"][-1]["system_managed"] = "true"
    with pytest.raises(ValidationError):
        _finalize_spec(bad, "forest")
    project = generate.generate_project(spec, tmp_path / "managed", base_dir=tmp_path)
    check = '''from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Book, Loan, CirculationEvent

class ManagedTests(TestCase):
    def test_effect_can_create_but_screens_and_admin_cannot_write(self):
        user = User.objects.create_superuser("root", "root@example.invalid", "test")
        self.client.force_login(user)
        book = Book.objects.create(title="One", available=1)
        loan = Loan.objects.create(book=book)
        create = reverse("circulationevent_create")
        self.assertEqual(self.client.get(create).status_code, 302)
        self.assertEqual(self.client.post(create, {"loan": loan.pk, "action": "forged"}).status_code, 302)
        self.assertFalse(CirculationEvent.objects.exists())
        self.client.post(reverse("loan_transition", kwargs={"pk": loan.pk, "action": "issue"}), {"revision": 0})
        event = CirculationEvent.objects.get()
        self.assertEqual(event.action, "issued")
        other = Book.objects.create(title="Other", available=1)
        for name in ("loan_update", "loan_delete"):
            url = reverse(name, args=[loan.pk])
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, {"book": other.pk}).status_code, 404)
        for name in ("admin:core_loan_change", "admin:core_loan_delete"):
            url = reverse(name, args=[loan.pk])
            response = self.client.get(url)
            if name.endswith("_change"):
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, 'name="_save"')
            else:
                self.assertEqual(response.status_code, 403)
            self.assertEqual(self.client.post(url, {"book": other.pk}).status_code, 403)
        loan.refresh_from_db()
        self.assertEqual((loan.book_id, loan.status), (book.pk, "issued"))
        self.assertEqual(self.client.get(reverse("circulationevent_detail", args=[event.pk])).status_code, 200)
        for name in ("circulationevent_update", "circulationevent_delete"):
            url = reverse(name, args=[event.pk])
            self.assertEqual(self.client.get(url).status_code, 302)
            self.assertEqual(self.client.post(url, {"loan": loan.pk, "action": "forged"}).status_code, 302)
        for name, args in (("admin:core_circulationevent_add", []),
                           ("admin:core_circulationevent_change", [event.pk]),
                           ("admin:core_circulationevent_delete", [event.pk])):
            url = reverse(name, args=args)
            response = self.client.get(url)
            if name.endswith("_change"):
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, 'name="_save"')
            else:
                self.assertEqual(response.status_code, 403)
            self.assertEqual(self.client.post(url, {"loan": loan.pk, "action": "forged"}).status_code, 403)
        self.client.post(reverse("admin:core_circulationevent_changelist"),
                         {"action": "delete_selected", "post": "yes", "_selected_action": [event.pk]})
        event.refresh_from_db()
        self.assertEqual((CirculationEvent.objects.count(), event.action), (1, "issued"))
'''
    (project / "core/tests/test_managed.py").write_text(check, encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core", "--noinput"], cwd=project,
                            env=generate._generated_project_env(), text=True, capture_output=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
