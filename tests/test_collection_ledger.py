"""Generic collection-to-balance effects, exercised in a generated application."""
import copy
import subprocess
import sys

import pytest
from pydantic import ValidationError

from generator import generate
from generator.spec_schema import AppSpec


def sample():
    fk = lambda name, target: {"name": name, "type": "foreignkey", "to": target, "required": True}
    text = lambda name: {"name": name, "type": "text", "required": True}
    quantity = lambda name: {"name": name, "type": "integer", "required": True}
    effect = {"kind": "adjust_collection_ledger", "entity": "Part", "via": "ticket",
              "parent_key": "location", "child_key": "asset", "target_entity": "Holding",
              "target_parent_key": "location", "target_child_key": "asset", "target_field": "count",
              "amount_field": "units", "direction": "increment", "ledger_entity": "Event", "max_items": 20,
              "ledger_fields": {"ticket": {"source": "self"}, "location": {"source": "field", "field": "location"},
                                "asset": {"source": "child_field", "field": "asset"},
                                "delta": {"source": "signed_amount"}}}
    decrement = dict(effect, direction="decrement")
    return {"app_name": "EquipmentLog", "theme": "forest", "roles": ["operator"], "entities": [
        {"name": "Location", "fields": [text("name")], "permissions": {"operator": "crud"}},
        {"name": "Asset", "fields": [text("name")], "permissions": {"operator": "crud"}},
        {"name": "Holding", "fields": [fk("location", "Location"), fk("asset", "Asset"), quantity("count")],
         "permissions": {"operator": "crud"}, "system_managed": True,
         "unique_together": [["location", "asset"]],
         "rules": [{"kind": "range", "field": "count", "min": 0, "message": "Nonnegative."}]},
        {"name": "Ticket", "fields": [text("reference"), fk("location", "Location"),
            {"name": "status", "type": "choice", "required": True, "options": ["draft", "added", "removed"]}],
         "permissions": {"operator": "crud"}, "workflow": {"field": "status", "initial": "draft", "lock_after_start": True,
             "transitions": [{"name": "add", "from_states": ["draft"], "to_state": "added", "roles": ["operator"], "effects": [effect]},
                             {"name": "remove", "from_states": ["draft"], "to_state": "removed", "roles": ["operator"], "effects": [decrement]}]}},
        {"name": "Part", "fields": [fk("ticket", "Ticket"), fk("asset", "Asset"), quantity("units")],
         "permissions": {"operator": "crud"}, "rules": [{"kind": "range", "field": "units", "min": 1, "message": "Positive."}]},
        {"name": "Event", "fields": [fk("ticket", "Ticket"), fk("location", "Location"), fk("asset", "Asset"), quantity("delta")],
         "permissions": {"operator": "crud"}, "system_managed": True}]}


@pytest.mark.parametrize("change", [
    lambda d: d["entities"][2].update(unique_together=[]),
    lambda d: d["entities"][2].update(system_managed=False),
    lambda d: d["entities"][5].update(system_managed=False),
    lambda d: d["entities"][4]["rules"][0].update(min=0),
    lambda d: d["entities"][3]["workflow"]["transitions"][0]["effects"][0]["ledger_fields"].pop("delta"),
    lambda d: d["entities"][3]["workflow"]["transitions"][0]["effects"][0].update(parent_key="reference"),
])
def test_invalid_ledger_definitions_are_rejected(change):
    data = copy.deepcopy(sample())
    change(data)
    with pytest.raises(ValidationError):
        AppSpec.model_validate(data)


def test_generated_ledger_actions_and_rollback(tmp_path):
    spec = AppSpec.model_validate(sample())
    project = generate.generate_project(spec, tmp_path / "equipment", base_dir=tmp_path)
    tests = '''from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Location, Asset, Holding, Ticket, Part, Event, AppforgeTransitionAudit

class LedgerTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("operator")
        Group.objects.create(name="operator").user_set.add(self.user)
        self.client.force_login(self.user)
        self.a = Location.objects.create(name="A")
        self.b = Location.objects.create(name="B")
        self.asset = Asset.objects.create(name="Meter")

    def ticket(self, site, amount):
        obj = Ticket.objects.create(reference="T", location=site)
        if amount is not None:
            Part.objects.create(ticket=obj, asset=self.asset, units=amount)
        return obj

    def action(self, obj, action):
        obj.refresh_from_db()
        return self.client.post(reverse("ticket_transition", kwargs={"pk": obj.pk, "action": action}),
                                {"revision": obj.appforge_revision})

    def test_success_once_scope_rollback_and_protection(self):
        empty = self.ticket(self.a, None)
        self.action(empty, "add")
        empty.refresh_from_db()
        self.assertEqual(empty.status, "draft")
        self.assertEqual(AppforgeTransitionAudit.objects.count(), 0)
        receipt = self.ticket(self.a, 10)
        self.action(receipt, "add")
        self.action(receipt, "add")
        self.assertEqual(Holding.objects.get(location=self.a, asset=self.asset).count, 10)
        self.assertFalse(Holding.objects.filter(location=self.b).exists())
        sale = self.ticket(self.a, 3)
        self.action(sale, "remove")
        self.action(sale, "remove")
        self.assertEqual(Holding.objects.get(location=self.a, asset=self.asset).count, 7)
        self.assertEqual(list(Event.objects.order_by("pk").values_list("delta", flat=True)), [10, -3])
        bad = self.ticket(self.a, 2)
        Part.objects.create(ticket=bad, asset=self.asset, units=6)
        self.action(bad, "remove")
        bad.refresh_from_db()
        self.assertEqual((bad.status, Holding.objects.get(location=self.a, asset=self.asset).count), ("draft", 7))
        self.assertEqual((Event.objects.count(), AppforgeTransitionAudit.objects.count()), (2, 2))
        wrong = self.ticket(self.b, 1)
        self.action(wrong, "remove")
        self.assertFalse(Holding.objects.filter(location=self.b).exists())
        self.assertEqual(Event.objects.count(), 2)
        line = Part.objects.get(ticket=sale)
        self.client.post(reverse("part_update", args=[line.pk]), {"ticket": sale.pk, "asset": self.asset.pk, "units": 1})
        line.refresh_from_db()
        self.assertEqual(line.units, 3)
        self.client.post(reverse("event_create"), {"ticket": sale.pk, "location": self.a.pk, "asset": self.asset.pk, "delta": 200})
        self.assertEqual(Event.objects.count(), 2)
'''
    (project / "core/tests/test_collection_ledger.py").write_text(tests, encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_collection_ledger", "--noinput"],
                            cwd=project, env=generate._generated_project_env(), text=True, capture_output=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
