"""Shared allocation guard uses locked authoritative document rows."""
import copy
import subprocess
import sys

import pytest
from pydantic import ValidationError

from generator import generate
from generator.spec_schema import AppSpec
from test_collection_ledger import sample as ledger_sample


def sample():
    data = ledger_sample()
    for entity in (data["entities"][4],):
        entity["fields"].append({"name": "price", "type": "decimal", "required": True, "decimal_places": 2})
        entity["rules"].append({"kind": "range", "field": "price", "min": 0, "message": "Nonnegative."})
    event = data["entities"][5]
    event["fields"][0]["required"] = False
    event["fields"].append({"name": "other_ticket", "type": "foreignkey", "to": "OtherTicket"})
    event["exactly_one"] = [["ticket", "other_ticket"]]
    other = copy.deepcopy(data["entities"][3])
    other["name"] = "OtherTicket"
    for transition in other["workflow"]["transitions"]:
        effect = transition["effects"][0]
        effect["entity"] = "OtherPart"
        effect["ledger_fields"] = copy.deepcopy(effect["ledger_fields"])
        effect["ledger_fields"]["other_ticket"] = effect["ledger_fields"].pop("ticket")
    part = copy.deepcopy(data["entities"][4])
    part["name"] = "OtherPart"
    part["fields"][0]["to"] = "OtherTicket"
    data["entities"].extend([other, part])
    data["entities"].append({
        "name": "Allocation", "permissions": {"operator": "crud"},
        "fields": [{"name": "ticket", "type": "foreignkey", "to": "Ticket"},
                   {"name": "other_ticket", "type": "foreignkey", "to": "OtherTicket"},
                   {"name": "amount", "type": "decimal", "required": True, "decimal_places": 2},
                   {"name": "status", "type": "choice", "required": True, "options": ["draft", "posted"]}],
        "exactly_one": [["ticket", "other_ticket"]],
        "rules": [{"kind": "range", "field": "amount", "min": 0.01, "message": "Positive amount required."}],
        "workflow": {"field": "status", "initial": "draft", "lock_after_start": True,
                     "transitions": [{"name": "post", "from_states": ["draft"], "to_state": "posted", "roles": ["operator"],
                         "effects": [{"kind": "guard_allocation", "amount_field": "amount", "posted_state": "posted",
                                      "max_lines": 20, "max_allocations": 50, "documents": [
                             {"relation": "ticket", "states": ["added"], "line_entity": "Part", "line_via": "ticket", "quantity_field": "units", "price_field": "price"},
                             {"relation": "other_ticket", "states": ["added"], "line_entity": "OtherPart", "line_via": "ticket", "quantity_field": "units", "price_field": "price"}]}]}]}})
    return data


@pytest.mark.parametrize("change", [
    lambda d: d["entities"][-1].update(exactly_one=[]),
    lambda d: d["entities"][-1]["fields"][2].update(decimal_places=4),
    lambda d: d["entities"][-1]["workflow"].update(lock_after_start=False),
    lambda d: d["entities"][-1]["workflow"]["transitions"][0]["effects"][0]["documents"][0].update(states=["draft"]),
    lambda d: d["entities"][4]["fields"][-1].update(decimal_places=3),
])
def test_invalid_allocation_definitions_are_rejected(change):
    data = sample()
    change(data)
    with pytest.raises(ValidationError):
        AppSpec.model_validate(data)


def test_generated_allocation_uses_authoritative_decimal_values(tmp_path):
    spec = AppSpec.model_validate(sample())
    project = generate.generate_project(spec, tmp_path / "project", base_dir=tmp_path)
    check = '''from decimal import Decimal
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Location, Asset, Ticket, Part, OtherTicket, OtherPart, Allocation, AppforgeTransitionAudit

class AllocationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("operator")
        Group.objects.create(name="operator").user_set.add(self.user)
        self.client.force_login(self.user)
        self.location = Location.objects.create(name="A")
        self.asset = Asset.objects.create(name="Meter")

    def post_action(self, entity, obj, name):
        obj.refresh_from_db()
        return self.client.post(reverse(entity + "_transition", kwargs={"pk": obj.pk, "action": name}),
                                {"revision": obj.appforge_revision})

    def test_partial_settlement_and_immutability(self):
        ticket = Ticket.objects.create(reference="T", location=self.location)
        Part.objects.create(ticket=ticket, asset=self.asset, units=3, price=Decimal("2.50"))
        self.post_action("ticket", ticket, "add")
        first = Allocation.objects.create(ticket=ticket, amount=Decimal("2.00"))
        self.post_action("allocation", first, "post")
        first.refresh_from_db()
        self.assertEqual(first.status, "posted")
        last = Allocation.objects.create(ticket=ticket, amount=Decimal("5.50"))
        self.post_action("allocation", last, "post")
        last.refresh_from_db()
        self.assertEqual(last.status, "posted")
        extra = Allocation.objects.create(ticket=ticket, amount=Decimal("0.01"))
        before = AppforgeTransitionAudit.objects.count()
        self.post_action("allocation", extra, "post")
        extra.refresh_from_db()
        self.assertEqual(extra.status, "draft")
        self.assertEqual(AppforgeTransitionAudit.objects.count(), before)
        self.assertEqual(self.client.post(reverse("allocation_update", args=[first.pk]),
                         {"ticket": ticket.pk, "amount": "1.00"}).status_code, 404)
        self.assertEqual(self.client.post(reverse("allocation_delete", args=[first.pk])).status_code, 404)
        first.refresh_from_db()
        self.assertEqual(first.amount, Decimal("2.00"))
        other = OtherTicket.objects.create(reference="O", location=self.location)
        OtherPart.objects.create(ticket=other, asset=self.asset, units=1, price=Decimal("1.05"))
        payment = Allocation.objects.create(other_ticket=other, amount=Decimal("1.05"))
        self.post_action("allocation", payment, "post")
        payment.refresh_from_db()
        self.assertEqual(payment.status, "draft")
        self.post_action("otherticket", other, "add")
        self.post_action("allocation", payment, "post")
        payment.refresh_from_db()
        self.assertEqual(payment.status, "posted")
        self.client.force_login(User.objects.create_user("unassigned"))
        forbidden = Allocation.objects.create(other_ticket=other, amount=Decimal("0.01"))
        before = AppforgeTransitionAudit.objects.count()
        self.post_action("allocation", forbidden, "post")
        forbidden.refresh_from_db()
        self.assertEqual((forbidden.status, AppforgeTransitionAudit.objects.count()), ("draft", before))
'''
    (project / "core/tests/test_guard_allocation.py").write_text(check, encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_guard_allocation", "--noinput"],
                            cwd=project, env=generate._generated_project_env(), text=True, capture_output=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
