"""Generated-app test for atomic stock write-offs through the normal forms."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import StockProduct, Writeoff, WriteoffLine


class WriteoffTests(TestCase):
    def test_stock_underflow_leaves_the_entire_draft_unchanged(self):
        clerk = User.objects.create_user("clerk")
        controller = User.objects.create_user("controller")
        Group.objects.create(name="stock_clerk").user_set.add(clerk)
        Group.objects.create(name="inventory_controller").user_set.add(controller)
        boxes = StockProduct.objects.create(sku="W-1", name="Boxes", on_hand=12)
        labels = StockProduct.objects.create(sku="W-2", name="Labels", on_hand=2)
        self.client.force_login(clerk)
        self.assertEqual(self.client.post(reverse("writeoff_create"), {
            "reference": "WO-1", "recorded_on": "2026-11-29", "reason": "Damaged in transit",
        }).status_code, 302)
        draft = Writeoff.objects.get(reference="WO-1")
        lines = [{"writeoff": draft.pk, "product": boxes.pk, "quantity": 3},
                 {"writeoff": draft.pk, "product": labels.pk, "quantity": 4}]
        self.assertContains(self.client.post(reverse("writeoffline_create"), {
            **lines[0], "quantity": 0,
        }), "Quantity must be at least one.")
        for line in lines:
            self.assertEqual(self.client.post(reverse("writeoffline_create"), line).status_code, 302)
        post = reverse("writeoff_transition", kwargs={"pk": draft.pk, "action": "post_writeoff"})

        self.assert_balances(draft, boxes, labels, ("draft", 2, 12, 2))
        self.assertEqual(self.client.post(post, {"revision": 2}).status_code, 302)
        self.assert_balances(draft, boxes, labels, ("draft", 2, 12, 2))
        self.client.force_login(controller)
        self.assertEqual(self.client.post(post, {"revision": 2}).status_code, 302)
        self.assert_balances(draft, boxes, labels, ("draft", 2, 12, 2))

        self.client.force_login(clerk)
        line = WriteoffLine.objects.get(product=labels)
        update = reverse("writeoffline_update", args=[line.pk])
        self.assertEqual(self.client.post(update, {**lines[1], "quantity": 1}).status_code, 302)
        line.refresh_from_db()
        self.assertEqual(line.quantity, 1)
        self.client.force_login(controller)
        self.assertEqual(self.client.post(post, {"revision": 2}).status_code, 302)
        self.assert_balances(draft, boxes, labels, ("draft", 3, 12, 2))
        self.assertEqual(self.client.post(post, {"revision": 3}).status_code, 302)
        self.assert_balances(draft, boxes, labels, ("posted", 4, 9, 1))
        self.client.post(post, {"revision": 4})
        self.client.post(update, {**lines[1], "quantity": 2})
        line.refresh_from_db()
        self.assertEqual(line.quantity, 1)
        self.assert_balances(draft, boxes, labels, ("posted", 4, 9, 1))

    def assert_balances(self, draft, boxes, labels, expected):
        for record in (draft, boxes, labels):
            record.refresh_from_db()
        self.assertEqual((draft.status, draft.appforge_revision, boxes.on_hand, labels.on_hand), expected)
