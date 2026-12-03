"""Forced file-backed SQLite contention, copied into a generated project."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
import sqlite3

from django.contrib import admin
from django.contrib.auth.models import Group, Permission, User
from django.contrib.admin.models import LogEntry
from django.contrib.messages import get_messages
from django.db import OperationalError, close_old_connections, connection, transaction
from django.db.models import F
from django.test import Client, RequestFactory, TransactionTestCase
from django.urls import reverse

from core.admin import _admin_write_with_retry
from core.models import AppforgeTransitionAudit, Order, OrderLine, Product


class FileLockChecks(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user("seller", password="test", is_staff=True)
        role = Group.objects.create(name="sales")
        role.user_set.add(self.user)
        role.permissions.set(Permission.objects.filter(content_type__app_label="core"))
        self.client.force_login(self.user)
        self.product = Product.objects.create(name="Stock", stock=5)
        self.order = Order.objects.create(reference="A", placed_on=date(2026, 1, 1))
        OrderLine.objects.create(order=self.order, product=self.product,
                                 quantity=2, unit_price=Decimal("1.0000"))

    def locked_post(self, url, data):
        locked, finished = Barrier(2), Barrier(2)

        def hold_writer():
            close_old_connections()
            connection.ensure_connection()
            identifier = id(connection.connection)
            try:
                with transaction.atomic():
                    Product.objects.filter(pk=self.product.pk).update(stock=F("stock") + 0)
                    locked.wait(timeout=10)
                    finished.wait(timeout=10)
            finally:
                close_old_connections()
            return identifier

        def submit():
            close_old_connections()
            connection.ensure_connection()
            identifier = id(connection.connection)
            # Force a deterministic busy result while the first transaction holds
            # the SQLite writer lock; this changes only this test connection.
            with connection.cursor() as cursor:
                cursor.execute("PRAGMA busy_timeout = 0")
            locked.wait(timeout=10)
            try:
                response = self.client.post(url, data)
                messages = [str(message) for message in get_messages(response.wsgi_request)]
                errors = list(response.context["form"].non_field_errors()) if response.context and "form" in response.context else []
                body = response.content.decode("utf-8") if response.status_code == 503 else ""
                return identifier, response.status_code, messages + errors + [body]
            finally:
                finished.wait(timeout=10)
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            holder = pool.submit(hold_writer)
            contender = pool.submit(submit)
            holder_id = holder.result(timeout=20)
            contender_id, status, feedback = contender.result(timeout=20)
        self.assertNotEqual(holder_id, contender_id)
        self.assertIn(status, (200, 302, 503))
        self.assertTrue(any("refresh" in text.lower() or "try again" in text.lower()
                            for text in feedback), feedback)

    def assert_unchanged(self):
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual((self.order.status, self.order.appforge_revision, self.product.stock),
                         ("draft", 0, 5))
        self.assertEqual(OrderLine.objects.filter(order=self.order).count(), 1)
        self.assertFalse(AppforgeTransitionAudit.objects.exists())

    def test_transition_writer_contention_requests_retry_without_partial_effects(self):
        self.locked_post(reverse("order_transition", kwargs={"pk": self.order.pk, "action": "confirm"}),
                         {"revision": 0})
        self.assert_unchanged()

    def test_child_creation_writer_contention_requests_retry_without_partial_writes(self):
        self.locked_post(reverse("orderline_create"), {
            "order": self.order.pk, "product": self.product.pk, "quantity": 1, "unit_price": "1"})
        self.assert_unchanged()

    def test_admin_child_creation_contention_requests_retry_without_partial_writes(self):
        self.locked_post(reverse("admin:core_orderline_add"), {
            "order": self.order.pk, "product": self.product.pk, "quantity": 1,
            "unit_price": "1", "_save": "Save"})
        self.assert_unchanged()

    def test_admin_child_delete_contention_requests_retry_without_partial_writes(self):
        line = OrderLine.objects.get(order=self.order)
        self.locked_post(reverse("admin:core_orderline_delete", args=[line.pk]), {"post": "yes"})
        self.assert_unchanged()

    def test_admin_bulk_delete_contention_requests_retry_without_partial_writes(self):
        line = OrderLine.objects.get(order=self.order)
        self.locked_post(reverse("admin:core_orderline_changelist"), {
            "action": "delete_selected", "_selected_action": [str(line.pk)], "post": "yes"})
        self.assert_unchanged()

    def test_admin_bulk_delete_rolls_back_log_if_delete_hits_lock(self):
        line = OrderLine.objects.get(order=self.order)
        existing_logs = LogEntry.objects.count()

        def locked(*args, **kwargs):
            cause = sqlite3.OperationalError("database is locked")
            cause.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise OperationalError("database is locked") from cause

        with patch.object(admin.site._registry[OrderLine], "delete_queryset", side_effect=locked):
            response = self.client.post(reverse("admin:core_orderline_changelist"), {
                "action": "delete_selected", "_selected_action": [str(line.pk)], "post": "yes"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("try again", response.content.decode("utf-8").lower())
        self.assertEqual(LogEntry.objects.count(), existing_logs)
        self.assert_unchanged()

    def test_admin_does_not_hide_other_database_errors(self):
        def fail():
            raise OperationalError("unrelated database error")
        with self.assertRaisesMessage(OperationalError, "unrelated database error"):
            _admin_write_with_retry(RequestFactory().post("/"), fail)
