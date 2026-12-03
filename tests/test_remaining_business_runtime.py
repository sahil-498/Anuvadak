"""Generated-app coverage for comparisons, arithmetic, and action mappings."""
import subprocess
import sys

from generator import generate
from generator.spec_schema import AppSpec


def test_generated_business_operations(tmp_path):
    comparisons = []
    comparison_fields = []
    for operator in ("lt", "lte", "eq", "gte", "gt"):
        comparison_fields.extend([
            {"name": f"{operator}_left", "type": "integer", "required": True},
            {"name": f"{operator}_right", "type": "integer", "required": True},
        ])
        comparisons.append({"kind": "compare", "field": f"{operator}_left", "operator": operator,
                            "other_field": f"{operator}_right", "message": f"{operator} comparison failed"})
    spec = AppSpec.model_validate({
        "app_name": "Operations", "theme": "midnight", "roles": ["operator"],
        "entities": [
            {"name": "Device", "fields": [
                {"name": "counter", "type": "integer", "required": True},
                {"name": "note", "type": "text", "required": True}],
             "permissions": {"operator": "crud"}},
            {"name": "WorkItem", "fields": [
                {"name": "device", "type": "foreignkey", "to": "Device", "required": True},
                {"name": "amount", "type": "integer", "required": True},
                {"name": "label", "type": "text", "required": True},
                {"name": "price", "type": "decimal", "required": True},
                {"name": "discount", "type": "decimal", "required": True},
                {"name": "status", "type": "choice", "required": True, "options": ["draft", "done"]}],
             "permissions": {"operator": "crud"},
             "calculations": [
                 {"name": "sum_value", "expression": {"op": "add", "left": {"op": "field", "field": "price"},
                                                           "right": {"op": "field", "field": "discount"}}},
                 {"name": "difference", "expression": {"op": "subtract", "left": {"op": "field", "field": "price"},
                                                            "right": {"op": "field", "field": "discount"}}}],
             "workflow": {"field": "status", "initial": "draft", "transitions": [{
                 "name": "finish", "from_states": ["draft"], "to_state": "done", "roles": ["operator"],
                 "preconditions": [{"kind": "range", "field": "amount", "min": 1, "message": "Amount must be positive."}],
                 "effects": [
                     {"kind": "set", "target": "self", "field": "label", "value": {"source": "literal", "value": "complete"}},
                     {"kind": "set", "target": "related", "relation": "device", "field": "counter", "value": {"source": "field", "field": "amount"}},
                     {"kind": "set", "target": "related", "relation": "device", "field": "note", "value": {"source": "literal", "value": "updated"}},
                     {"kind": "create", "entity": "Record", "fields": {
                         "work": {"source": "self"}, "device": {"source": "field", "field": "device"},
                         "text": {"source": "field", "field": "label"}}},
                 ]}]}},
            {"name": "Record", "fields": [
                {"name": "work", "type": "foreignkey", "to": "WorkItem", "required": True},
                {"name": "device", "type": "foreignkey", "to": "Device", "required": True},
                {"name": "text", "type": "text", "required": True}],
             "permissions": {"operator": "crud"}},
            {"name": "Comparison", "fields": comparison_fields, "rules": comparisons,
             "permissions": {"operator": "crud"}},
        ],
    })
    output = generate.generate_project(spec, tmp_path / "generated", base_dir=tmp_path)
    (output / "core" / "tests" / "test_remaining_business.py").write_text('''
from decimal import Decimal
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from core.calculations import calculate
from core.models import AppforgeTransitionAudit, Comparison, Device, Record, WorkItem
from core.registry import get_entity

class RemainingBusinessTest(TestCase):
    def setUp(self):
        group = Group.objects.create(name="operator")
        self.user = User.objects.create_user(username="operator")
        self.user.groups.add(group)
        self.client.force_login(self.user)

    def test_comparisons(self):
        values = {"lt_left": 1, "lt_right": 2, "lte_left": 2, "lte_right": 2,
                  "eq_left": 2, "eq_right": 2, "gte_left": 2, "gte_right": 2,
                  "gt_left": 3, "gt_right": 2}
        Comparison(**values).full_clean()
        for op, bad in (("lt", 2), ("lte", 3), ("eq", 1), ("gte", 1), ("gt", 2)):
            invalid = dict(values)
            invalid[op + "_left"] = bad
            with self.subTest(op=op), self.assertRaisesMessage(ValidationError, op + " comparison failed"):
                Comparison(**invalid).full_clean()

    def test_arithmetic_preconditions_and_mapped_effects(self):
        device = Device.objects.create(counter=8, note="original")
        work = WorkItem.objects.create(device=device, amount=0, label="draft", price=Decimal("1.2001"), discount=Decimal("0.1002"))
        entity = get_entity("WorkItem")
        self.assertEqual(calculate(self.user, entity, work, "sum_value"), Decimal("1.3003"))
        self.assertEqual(calculate(self.user, entity, work, "difference"), Decimal("1.0999"))
        url = reverse("workitem_transition", kwargs={"pk": work.pk, "action": "finish"})
        response = self.client.post(url, {"revision": 0}, follow=True)
        self.assertContains(response, "Amount must be positive.")
        work.refresh_from_db(); device.refresh_from_db()
        self.assertEqual((work.status, work.appforge_revision, work.label), ("draft", 0, "draft"))
        self.assertEqual((device.counter, device.note), (8, "original"))
        self.assertFalse(Record.objects.exists())
        self.assertFalse(AppforgeTransitionAudit.objects.exists())
        work.amount = 3
        work.save()
        response = self.client.post(url, {"revision": 0}, follow=True)
        self.assertContains(response, "Action completed.")
        work.refresh_from_db(); device.refresh_from_db()
        self.assertEqual((work.status, work.label), ("done", "complete"))
        self.assertEqual((device.counter, device.note), (3, "updated"))
        record = Record.objects.get()
        self.assertEqual((record.work_id, record.device_id, record.text), (work.pk, device.pk, "complete"))
        self.assertEqual(AppforgeTransitionAudit.objects.count(), 1)
''', encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_remaining_business", "--noinput"],
                            cwd=output, env=generate._generated_project_env(), capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + "\n" + result.stderr
