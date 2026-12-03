from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier

from django.contrib.auth.models import Group, Permission, User
from django.db import close_old_connections, connection
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from core.models import AppforgeTransitionAudit, Order, OrderLine, Product


class SalesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("seller", password="test", is_staff=True)
        group = Group.objects.create(name="sales")
        group.user_set.add(self.user)
        group.permissions.set(Permission.objects.filter(content_type__app_label="core"))
        self.client.force_login(self.user)
        self.product = Product.objects.create(name="Pencil", stock=5)
        self.order = Order.objects.create(reference="A", placed_on=date(2026, 1, 2))

    def add_line(self, quantity, price="1.2500", order=None):
        return self.client.post(reverse("orderline_create"), {"order": (order or self.order).pk,
                                "product": self.product.pk, "quantity": quantity, "unit_price": price})

    def action(self, name, revision):
        return self.client.post(reverse("order_transition", kwargs={"pk": self.order.pk, "action": name}), {"revision": revision})

    def test_contextual_line_binds_authorized_parent_and_obeys_workflow_lock(self):
        other = Order.objects.create(reference="B", placed_on=date(2026, 1, 3))
        detail = self.client.get(reverse("order_detail", args=[self.order.pk]))
        self.assertContains(detail, "No related records yet.")
        self.assertContains(detail, "parent_field=order")
        url = reverse("orderline_create") + f"?parent_field=order&parent_id={self.order.pk}"
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, {"order": other.pk, "product": self.product.pk,
                                         "quantity": 2, "unit_price": "1.2500"})
        self.assertEqual(response.status_code, 302)
        line = OrderLine.objects.get()
        self.assertEqual(line.order_id, self.order.pk)
        self.assertContains(self.client.get(reverse("order_detail", args=[self.order.pk])), str(line))
        self.assertEqual(self.client.get(reverse("orderline_create") + "?parent_field=product&parent_id=1").status_code, 404)
        self.assertEqual(self.client.get(reverse("orderline_create") + "?parent_field=order&parent_id=99999999999999999999").status_code, 404)
        self.order.refresh_from_db()
        self.action("confirm", self.order.appforge_revision)
        response = self.client.post(url, {"order": other.pk, "product": self.product.pk,
                                         "quantity": 1, "unit_price": "1.0000"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(OrderLine.objects.count(), 1)
        self.assertNotContains(self.client.get(reverse("order_detail", args=[self.order.pk])), "parent_field=order")

    def test_empty_stale_duplicate_products_calculation_and_cancel(self):
        self.action("confirm", 0)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "draft")
        self.assertEqual(self.add_line(2).status_code, 302)
        self.assertEqual(self.add_line(1, "2.0000").status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.appforge_revision, 2)
        self.action("confirm", 0)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "draft")
        self.action("confirm", 2)
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual((self.order.status, self.product.stock), ("confirmed", 2))
        detail = self.client.get(reverse("order_detail", args=[self.order.pk]))
        self.assertContains(detail, "4.5000")
        report = self.client.get(reverse("business_report", args=["monthly_sales"]))
        self.assertEqual(report.context["rows"][0][1], Decimal("4.5000"))
        self.action("cancel", self.order.appforge_revision)
        self.action("cancel", self.order.appforge_revision)
        self.product.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual((self.order.status, self.product.stock), ("cancelled", 5))
        self.assertEqual(AppforgeTransitionAudit.objects.filter(entity="Order").count(), 2)

    def test_insufficient_stock_rolls_back_and_started_lines_are_locked(self):
        self.add_line(2)
        self.add_line(4)
        self.order.refresh_from_db()
        self.action("confirm", self.order.appforge_revision)
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual((self.order.status, self.product.stock), ("draft", 5))
        self.assertFalse(AppforgeTransitionAudit.objects.exists())
        line = OrderLine.objects.order_by("pk").last()
        self.client.post(reverse("orderline_delete", args=[line.pk]))
        self.order.refresh_from_db()
        self.action("confirm", self.order.appforge_revision)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "confirmed")
        line = OrderLine.objects.get()
        other = Order.objects.create(reference="B", placed_on=date(2026, 1, 3))
        self.add_line(1)
        self.client.post(reverse("orderline_update", args=[line.pk]),
                         {"order": other.pk, "product": self.product.pk, "quantity": 3, "unit_price": "1.2500"})
        self.client.post(reverse("orderline_delete", args=[line.pk]))
        line.refresh_from_db()
        self.assertEqual((OrderLine.objects.count(), line.order_id, line.quantity), (1, self.order.pk, 2))
        response = self.client.post(reverse("admin:core_orderline_change", args=[line.pk]),
                                    {"order": other.pk, "product": self.product.pk, "quantity": 3, "unit_price": "1.2500", "_save": "Save"})
        self.assertEqual(response.status_code, 403)
        line.refresh_from_db()
        self.assertEqual((line.order_id, line.quantity), (self.order.pk, 2))


class SalesSQLiteTests(TransactionTestCase):
    def test_competing_orders_claim_stock_once(self):
        self.assertEqual(connection.vendor, "sqlite")
        user = User.objects.create_user("worker", password="test")
        Group.objects.create(name="sales").user_set.add(user)
        product = Product.objects.create(name="Last item", stock=1)
        orders = [Order.objects.create(reference=str(i), placed_on=date(2026, 1, 1)) for i in range(2)]
        for order in orders:
            OrderLine.objects.create(order=order, product=product, quantity=1, unit_price=Decimal("2.0000"))
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(user)
        barrier = Barrier(2)

        def confirm(index):
            close_old_connections()
            connection.ensure_connection()
            identifier = id(connection.connection)
            barrier.wait(timeout=10)
            response = clients[index].post(reverse("order_transition", kwargs={"pk": orders[index].pk, "action": "confirm"}), {"revision": 0})
            close_old_connections()
            return identifier, response.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(confirm, range(2)))
        self.assertNotEqual(results[0][0], results[1][0])
        self.assertTrue(all(status == 302 for _, status in results), results)
        product.refresh_from_db()
        self.assertEqual(product.stock, 0)
        self.assertEqual(Order.objects.filter(status="confirmed").count(), 1)
        self.assertEqual(AppforgeTransitionAudit.objects.filter(entity="Order").count(), 1)
