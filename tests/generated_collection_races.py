from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier, Event
from unittest.mock import patch
import sqlite3

from django.contrib.auth.models import Group, Permission, User
from django.db import OperationalError, close_old_connections, connection
from django.forms.models import ModelChoiceIterator
from django.contrib.admin.models import LogEntry
from django.contrib.messages import get_messages
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from core.models import AppforgeTransitionAudit, Order, OrderLine, Product


class CollectionAdminChecks(TestCase):
    def test_bulk_delete_rolls_back_if_any_parent_started(self):
        user = User.objects.create_user("admin_staff", password="test", is_staff=True)
        role = Group.objects.create(name="sales")
        role.user_set.add(user)
        role.permissions.set(Permission.objects.filter(content_type__app_label="core"))
        self.client.force_login(user)
        product = Product.objects.create(name="item", stock=10)
        orders = [Order.objects.create(reference=str(i), placed_on=date(2026, 1, 1)) for i in range(2)]
        lines = [OrderLine.objects.create(order=order, product=product, quantity=1, unit_price=Decimal("2")) for order in orders]
        self.client.post(reverse("order_transition", kwargs={"pk": orders[1].pk, "action": "confirm"}), {"revision": 0})
        response = self.client.post(reverse("admin:core_orderline_changelist"), {
            "action": "delete_selected", "_selected_action": [str(line.pk) for line in lines], "post": "yes",
        })
        self.assertEqual(response.status_code, 403)
        self.assertEqual(OrderLine.objects.count(), 2)
        orders[0].refresh_from_db()
        self.assertEqual(orders[0].appforge_revision, 0)


class CollectionRaceChecks(TransactionTestCase):
    def setUp(self):
        self.assertEqual(connection.vendor, "sqlite")
        user = User.objects.create_user("sales_user", password="test")
        Group.objects.create(name="sales").user_set.add(user)
        self.product = Product.objects.create(name="item", stock=10)
        self.order = Order.objects.create(reference="A", placed_on=date(2026, 1, 1))
        self.other = Order.objects.create(reference="B", placed_on=date(2026, 1, 1))
        self.line = OrderLine.objects.create(order=self.order, product=self.product, quantity=2, unit_price=Decimal("2"))
        self.clients = [Client(), Client()]
        for client in self.clients:
            client.force_login(user)

    def run_race(self, action):
        barrier = Barrier(2)
        def worker(index):
            close_old_connections()
            connection.ensure_connection()
            identifier = id(connection.connection)
            barrier.wait(timeout=10)
            if index == 0:
                response = self.clients[0].post(reverse("order_transition", kwargs={"pk": self.order.pk, "action": "confirm"}), {"revision": 0})
            else:
                response = action(self.clients[1])
            close_old_connections()
            return identifier, response.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, range(2)))
        self.assertNotEqual(results[0][0], results[1][0])
        self.assertTrue(all(status in (200, 302) for _, status in results), results)
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.line.refresh_from_db()
        quantity = sum(OrderLine.objects.filter(order=self.order).values_list("quantity", flat=True))
        if self.order.status == "confirmed":
            self.assertEqual(self.product.stock, 10 - quantity)
            self.assertEqual(AppforgeTransitionAudit.objects.filter(entity="Order").count(), 1)
        else:
            self.assertEqual(self.product.stock, 10)
            self.assertFalse(AppforgeTransitionAudit.objects.exists())

    def test_deferred_form_render_contention_rolls_back(self):
        # The invalid form defers its relationship choices until rendering.
        # Hold a separate real SQLite write lock exactly at that boundary.
        start, locked, finished = Event(), Event(), Event()
        original = ModelChoiceIterator.__iter__
        def render_choices(iterator):
            start.set()
            self.assertTrue(locked.wait(10))
            with connection.cursor() as cursor:
                cursor.execute("PRAGMA busy_timeout = 0")
            # The original iterator now queries the locked relationship table.
            return original(iterator)
        def holder():
            close_old_connections()
            try:
                self.assertTrue(start.wait(10))
                with connection.cursor() as cursor:
                    cursor.execute("BEGIN EXCLUSIVE")
                    try:
                        cursor.execute("UPDATE core_order SET reference = reference WHERE id = %s", [self.order.pk])
                        locked.set()
                        self.assertTrue(finished.wait(10))
                    finally:
                        cursor.execute("ROLLBACK")
            finally:
                close_old_connections()
        before_logs = LogEntry.objects.count()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(holder)
            try:
                with patch.object(ModelChoiceIterator, "__iter__", render_choices):
                    response = self.clients[1].post(reverse("orderline_update", args=[self.line.pk]),
                        {"order": self.other.pk, "product": self.product.pk, "quantity": "invalid", "unit_price": "2"})
                self.assertEqual(response.status_code, 302)
                self.assertTrue(any("database is busy" in str(m).lower() for m in get_messages(response.wsgi_request)))
            finally:
                finished.set()
                future.result(timeout=20)
        self.line.refresh_from_db()
        self.order.refresh_from_db()
        self.other.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual((self.line.order_id, self.line.quantity), (self.order.pk, 2))
        self.assertEqual((self.order.appforge_revision, self.other.appforge_revision, self.product.stock), (0, 0, 10))
        self.assertFalse(AppforgeTransitionAudit.objects.exists())
        self.assertEqual(LogEntry.objects.count(), before_logs)

    def test_lock_after_parent_claim_rolls_back_business_changes(self):
        from core import views
        original = views.claim_collection_parents
        def fail_after_claim(*args, **kwargs):
            original(*args, **kwargs)
            cause = sqlite3.OperationalError("database is locked")
            cause.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise OperationalError("database is locked") from cause
        before_logs = LogEntry.objects.count()
        with patch.object(views, "claim_collection_parents", side_effect=fail_after_claim):
            response = self.clients[1].post(reverse("orderline_update", args=[self.line.pk]),
                {"order": self.other.pk, "product": self.product.pk, "quantity": 3, "unit_price": "2"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(any("database is busy" in str(m).lower() for m in get_messages(response.wsgi_request)))
        self.line.refresh_from_db()
        self.order.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual((self.line.order_id, self.line.quantity), (self.order.pk, 2))
        self.assertEqual((self.order.appforge_revision, self.other.appforge_revision), (0, 0))
        self.assertFalse(AppforgeTransitionAudit.objects.exists())
        self.assertEqual(LogEntry.objects.count(), before_logs)

    def test_deferred_render_does_not_hide_other_database_errors(self):
        with patch.object(ModelChoiceIterator, "__iter__", side_effect=OperationalError("unrelated database failure")):
            with self.assertRaisesMessage(OperationalError, "unrelated database failure"):
                self.clients[1].post(reverse("orderline_update", args=[self.line.pk]),
                    {"order": self.other.pk, "product": self.product.pk, "quantity": "invalid", "unit_price": "2"})

    def test_unauthorized_edit_is_rejected_before_form_render(self):
        outsider = User.objects.create_user("outsider", password="test")
        self.clients[1].force_login(outsider)
        with patch.object(ModelChoiceIterator, "__iter__", side_effect=AssertionError("form rendered")):
            response = self.clients[1].post(reverse("orderline_update", args=[self.line.pk]),
                {"order": self.other.pk, "product": self.product.pk, "quantity": 3, "unit_price": "2"})
        self.assertEqual(response.status_code, 302)
        self.line.refresh_from_db()
        self.assertEqual((self.line.order_id, self.line.quantity), (self.order.pk, 2))

    def test_create_line_races_confirmation(self):
        def create(client):
            return client.post(reverse("orderline_create"), {"order": self.order.pk, "product": self.product.pk, "quantity": 3, "unit_price": "2"})
        self.run_race(create)
        if self.order.status == "confirmed":
            self.assertEqual(OrderLine.objects.filter(order=self.order).count(), 1)

    def test_reassign_and_edit_line_races_confirmation(self):
        def edit(client):
            return client.post(reverse("orderline_update", args=[self.line.pk]), {"order": self.other.pk, "product": self.product.pk, "quantity": 3, "unit_price": "2"})
        self.run_race(edit)
        if self.order.status == "confirmed":
            self.assertEqual((self.line.order_id, self.line.quantity), (self.order.pk, 2))

    def test_two_connections_race_reassignment(self):
        third = Order.objects.create(reference="C", placed_on=date(2026, 1, 1))
        barrier = Barrier(2)
        def move(index):
            close_old_connections()
            connection.ensure_connection()
            identifier = id(connection.connection)
            barrier.wait(timeout=10)
            destination = (self.other, third)[index]
            response = self.clients[index].post(reverse("orderline_update", args=[self.line.pk]),
                {"order": destination.pk, "product": self.product.pk, "quantity": 2, "unit_price": "2"})
            close_old_connections()
            return identifier, response.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(move, range(2)))
        self.assertNotEqual(results[0][0], results[1][0])
        self.assertTrue(all(status in (200, 302) for _, status in results), results)
        self.line.refresh_from_db()
        self.other.refresh_from_db()
        third.refresh_from_db()
        if self.other.appforge_revision and third.appforge_revision:
            # Both transfers must claim the intermediate parent on departure.
            intermediate = third if self.line.order_id == self.other.pk else self.other
            self.assertGreaterEqual(intermediate.appforge_revision, 2)
        if self.other.appforge_revision or third.appforge_revision:
            self.assertIn(self.line.order_id, (self.other.pk, third.pk))
