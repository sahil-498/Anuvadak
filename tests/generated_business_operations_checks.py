from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from pathlib import Path
from threading import Barrier

from django.contrib.auth.models import Group, User
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from core.models import (AppforgeTransitionAudit, Category, Customer, Payment, Product,
                         Purchase, PurchaseLine, SalesOrder, SalesOrderLine, StockBalance,
                         StockMovement, Supplier, Warehouse)


class JourneyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("manager")
        Group.objects.create(name="manager").user_set.add(self.user)
        self.client.force_login(self.user)

    def create(self, name, values):
        response = self.client.post(reverse(name + "_create"), values)
        self.assertEqual(response.status_code, 302, response.content[:2000])

    def action(self, name, obj, action, client=None):
        obj.refresh_from_db()
        return (client or self.client).post(reverse(name + "_transition", kwargs={"pk": obj.pk, "action": action}),
                                            {"revision": obj.appforge_revision})

    def test_onboarding_links_to_safe_starter_records(self):
        self.assertNotContains(self.client.get(reverse("dashboard")), "Set up your application")
        root = User.objects.create_superuser("onboarding_root", password="test")
        self.client.force_login(root)
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, "Set up your application")
        self.assertContains(page, reverse("category_create"))
        self.assertContains(page, reverse("warehouse_create"))
        self.assertNotContains(page, reverse("stockbalance_create"))
        Category.objects.create(name="Tools")
        self.assertNotContains(self.client.get(reverse("dashboard")), "Set up your application")

    def test_navigation_reflects_access_and_registered_features(self):
        page = self.client.get(reverse("dashboard"))
        for label in ("Purchasing", "Sales", "Inventory", "Payments", "Reports"):
            self.assertContains(page, label)
        for route in ("purchase_list", "salesorder_list", "stockbalance_list", "payment_list"):
            self.assertContains(page, reverse(route))
        seller = User.objects.create_user("navigation_seller")
        Group.objects.create(name="sales").user_set.add(seller)
        self.client.force_login(seller)
        page = self.client.get(reverse("dashboard"))
        self.assertNotContains(page, reverse("purchase_list"))
        self.assertContains(page, reverse("salesorder_list"))
        self.assertEqual(self.client.get(reverse("purchase_list")).status_code, 302)
        self.assertEqual(self.client.get(reverse("business_report", args=["supplier_outstanding"])).status_code, 403)

    def test_connected_journey_reports_and_forbidden_writes(self):
        self.create("category", {"name": "Tools"})
        category = Category.objects.get()
        self.create("product", {"sku": "P-1", "name": "Meter", "category": category.pk})
        self.create("supplier", {"name": "Supplier", "contact": "Supply desk"})
        self.create("customer", {"name": "Customer", "contact": "Sales desk"})
        self.create("warehouse", {"name": "Warehouse A"})
        self.create("warehouse", {"name": "Warehouse B"})
        product, supplier, customer = Product.objects.get(), Supplier.objects.get(), Customer.objects.get()
        a, b = Warehouse.objects.get(name="Warehouse A"), Warehouse.objects.get(name="Warehouse B")
        self.create("purchase", {"reference": "PO-1", "supplier": supplier.pk, "warehouse": a.pk, "purchase_date": "2026-01-02"})
        purchase = Purchase.objects.get()
        url = reverse("purchaseline_create") + f"?parent_field=purchase&parent_id={purchase.pk}"
        self.assertContains(self.client.get(reverse("purchase_detail", args=[purchase.pk])), "Add Purchase Line")
        response = self.client.post(url, {"purchase": 999999, "product": product.pk, "quantity": 10, "unit_cost": "2.50"})
        self.assertRedirects(response, reverse("purchase_detail", args=[purchase.pk]))
        line = PurchaseLine.objects.get()
        detail = self.client.get(reverse("purchase_detail", args=[purchase.pk]))
        self.assertContains(detail, "25.0000")
        self.assertContains(detail, reverse("purchaseline_detail", args=[line.pk]))
        self.assertContains(detail, ">receive</button>")
        self.assertEqual(line.purchase_id, purchase.pk)
        self.action("purchase", purchase, "receive")
        self.action("purchase", purchase, "receive")
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "received")
        self.assertEqual(StockBalance.objects.get(product=product, warehouse=a).on_hand, 10)
        with self.assertRaises(IntegrityError), transaction.atomic():
            StockBalance.objects.create(product=product, warehouse=a, on_hand=0)
        self.assertFalse(StockBalance.objects.filter(warehouse=b).exists())
        self.assertEqual(self.client.post(reverse("purchase_update", args=[purchase.pk]), {}).status_code, 404)
        self.assertEqual(self.client.post(reverse("purchaseline_delete", args=[line.pk])).status_code, 302)
        self.assertTrue(PurchaseLine.objects.filter(pk=line.pk).exists())
        self.create("salesorder", {"reference": "SO-1", "customer": customer.pk, "warehouse": a.pk, "order_date": "2026-01-03"})
        order = SalesOrder.objects.get()
        self.create("salesorderline", {"sales_order": order.pk, "product": product.pk, "quantity": 3, "unit_price": "5.00"})
        self.action("salesorder", order, "confirm")
        self.action("salesorder", order, "confirm")
        order.refresh_from_db()
        self.assertEqual((order.status, StockBalance.objects.get(product=product, warehouse=a).on_hand), ("confirmed", 7))
        sale_line = SalesOrderLine.objects.get(sales_order=order)
        self.client.post(reverse("salesorderline_update", args=[sale_line.pk]),
                         {"sales_order": order.pk, "product": product.pk, "quantity": 1, "unit_price": "1.00"})
        self.client.post(reverse("salesorderline_delete", args=[sale_line.pk]))
        sale_line.refresh_from_db()
        self.assertEqual((sale_line.quantity, sale_line.unit_price), (3, Decimal("5.00")))
        self.assertEqual(list(StockMovement.objects.order_by("pk").values_list("quantity_change", flat=True)), [10, -3])
        self.assertEqual(StockMovement.objects.get(quantity_change=10).purchase_id, purchase.pk)
        self.assertEqual(StockMovement.objects.get(quantity_change=-3).sales_order_id, order.pk)
        self.assertContains(self.client.get(reverse("salesorder_detail", args=[order.pk])), "15.0000")
        payment_url = reverse("payment_create") + f"?parent_field=sales_order&parent_id={order.pk}"
        self.assertContains(self.client.get(reverse("salesorder_detail", args=[order.pk])), "Record Payment")
        response = self.client.post(payment_url, {"reference": "PAY-1", "purchase": "", "sales_order": 999999,
                                                 "amount": "5.00", "payment_date": "2026-01-04"})
        self.assertEqual(response.status_code, 302)
        first = Payment.objects.get(reference="PAY-1")
        self.assertEqual(first.sales_order_id, order.pk)
        self.action("payment", first, "post")
        self.assertContains(self.client.get(reverse("salesorder_detail", args=[order.pk])), "10.0000")
        self.create("payment", {"reference": "PAY-2", "purchase": "", "sales_order": order.pk, "amount": "10.00", "payment_date": "2026-01-05"})
        self.action("payment", Payment.objects.get(reference="PAY-2"), "post")
        self.create("payment", {"reference": "EXCESS", "purchase": "", "sales_order": order.pk, "amount": "0.01", "payment_date": "2026-01-05"})
        excess = Payment.objects.get(reference="EXCESS")
        audit_before = AppforgeTransitionAudit.objects.count()
        order.refresh_from_db()
        revision_before = order.appforge_revision
        self.action("payment", excess, "post")
        excess.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual((excess.status, AppforgeTransitionAudit.objects.count()), ("draft", audit_before))
        self.assertEqual(order.appforge_revision, revision_before)
        self.create("payment", {"reference": "SUP-1", "purchase": purchase.pk, "sales_order": "", "amount": "10.00", "payment_date": "2026-01-06"})
        self.action("payment", Payment.objects.get(reference="SUP-1"), "post")
        self.assertContains(self.client.get(reverse("purchase_detail", args=[purchase.pk])), "15.0000")
        first.refresh_from_db()
        self.assertEqual(self.client.post(reverse("payment_update", args=[first.pk]), {"amount": "1.00"}).status_code, 404)
        self.assertEqual(self.client.post(reverse("payment_delete", args=[first.pk])).status_code, 404)
        root = User.objects.create_superuser("root", "root@example.invalid", "test")
        self.client.force_login(root)
        self.assertEqual(self.client.post(reverse("admin:core_payment_change", args=[first.pk]), {"amount": "1.00"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:core_payment_delete", args=[first.pk])).status_code, 403)
        self.client.force_login(self.user)
        response = self.client.post(reverse("payment_create"), {"reference": "BAD", "purchase": purchase.pk,
                                    "sales_order": order.pk, "amount": "1.00", "payment_date": "2026-01-07"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Payment.objects.filter(reference="BAD").exists())
        response = self.client.post(reverse("payment_create"), {"reference": "MISSING", "amount": "1.00", "payment_date": "2026-01-07"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Payment.objects.filter(reference="MISSING").exists())
        response = self.client.post(reverse("payment_create"), {"reference": "ROUND", "purchase": purchase.pk,
                                    "amount": "1.005", "payment_date": "2026-01-07"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Payment.objects.filter(reference="ROUND").exists())
        self.assertEqual(self.client.post(reverse("stockmovement_create"), {}).status_code, 302)
        self.assertEqual(self.client.post(reverse("stockbalance_update", args=[StockBalance.objects.get().pk]), {"on_hand": 200}).status_code, 302)
        self.assertEqual(StockBalance.objects.get().on_hand, 7)
        sales_report = self.client.get(reverse("business_report", args=["confirmed_sales_by_month"]))
        purchases_report = self.client.get(reverse("business_report", args=["received_purchases_by_month"]))
        self.assertEqual(sales_report.context["rows"][0][1], Decimal("15.0000"))
        self.assertEqual(purchases_report.context["rows"][0][1], Decimal("25.0000"))
        self.assertEqual(sales_report.context["rows"][0][0], date(2026, 1, 1))
        self.assertEqual(purchases_report.context["rows"][0][0], date(2026, 1, 1))
        self.assertContains(self.client.get(reverse("business_report", args=["stock_by_product_and_warehouse"])), "Meter")
        self.assertContains(self.client.get(reverse("business_report", args=["customer_outstanding"])), "0.0000")
        self.assertContains(self.client.get(reverse("business_report", args=["supplier_outstanding"])), "15.0000")
        self.assertContains(self.client.get(reverse("business_report", args=["inventory_movement_history"])), "-3")
        self.action("salesorder", order, "cancel")
        order.refresh_from_db()
        self.assertEqual(order.status, "confirmed")
        cross = SalesOrder.objects.create(reference="OTHER-WAREHOUSE", customer=customer, warehouse=b, order_date=date(2026, 1, 7))
        SalesOrderLine.objects.create(sales_order=cross, product=product, quantity=1, unit_price=Decimal("1.00"))
        self.action("salesorder", cross, "confirm")
        cross.refresh_from_db()
        self.assertEqual((cross.status, StockBalance.objects.get(warehouse=a).on_hand), ("draft", 7))
        self.assertFalse(StockBalance.objects.filter(warehouse=b).exists())
        self.assertEqual(StockMovement.objects.count(), 2)

    def test_empty_shortfall_and_role_checks(self):
        category = Category.objects.create(name="C")
        product = Product.objects.create(sku="X", name="X", category=category)
        supplier = Supplier.objects.create(name="S", contact="S")
        customer = Customer.objects.create(name="C", contact="C")
        warehouse = Warehouse.objects.create(name="A")
        purchase = Purchase.objects.create(reference="EMPTY", supplier=supplier, warehouse=warehouse, purchase_date=date(2026, 1, 1))
        self.action("purchase", purchase, "receive")
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "draft")
        self.assertFalse(AppforgeTransitionAudit.objects.exists())
        self.action("purchase", purchase, "cancel")
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "cancelled")
        receipt = Purchase.objects.create(reference="REC", supplier=supplier, warehouse=warehouse, purchase_date=date(2026, 1, 1))
        PurchaseLine.objects.create(purchase=receipt, product=product, quantity=5, unit_cost=Decimal("1.00"))
        self.action("purchase", receipt, "receive")
        order = SalesOrder.objects.create(reference="SHORT", customer=customer, warehouse=warehouse, order_date=date(2026, 1, 2))
        SalesOrderLine.objects.create(sales_order=order, product=product, quantity=2, unit_price=Decimal("1.00"))
        SalesOrderLine.objects.create(sales_order=order, product=product, quantity=4, unit_price=Decimal("1.00"))
        audit, movements = AppforgeTransitionAudit.objects.count(), StockMovement.objects.count()
        self.action("salesorder", order, "confirm")
        order.refresh_from_db()
        self.assertEqual((order.status, StockBalance.objects.get().on_hand), ("draft", 5))
        self.assertEqual((AppforgeTransitionAudit.objects.count(), StockMovement.objects.count()), (audit, movements))
        denied = User.objects.create_user("denied")
        self.client.force_login(denied)
        self.action("salesorder", order, "confirm")
        self.assertEqual(self.client.get(reverse("business_report", args=["customer_outstanding"])).status_code, 403)
        order.refresh_from_db()
        self.assertEqual((order.status, StockBalance.objects.get().on_hand), ("draft", 5))

    def test_inventory_action_is_distinct_from_draft_edit_permission(self):
        category = Category.objects.create(name="C")
        product = Product.objects.create(sku="P", name="P", category=category)
        supplier = Supplier.objects.create(name="S", contact="S")
        warehouse = Warehouse.objects.create(name="A")
        purchase = Purchase.objects.create(reference="PO", supplier=supplier, warehouse=warehouse, purchase_date=date(2026, 1, 1))
        PurchaseLine.objects.create(purchase=purchase, product=product, quantity=2, unit_cost=Decimal("1.00"))
        inventory = User.objects.create_user("inventory")
        Group.objects.create(name="inventory").user_set.add(inventory)
        self.client.force_login(inventory)
        self.assertContains(self.client.get(reverse("purchase_detail", args=[purchase.pk])), ">receive</button>")
        self.assertEqual(self.client.post(reverse("purchase_update", args=[purchase.pk]), {"reference": "FORGED"}).status_code, 302)
        self.action("purchase", purchase, "receive")
        purchase.refresh_from_db()
        self.assertEqual((purchase.reference, purchase.status, StockBalance.objects.get().on_hand), ("PO", "received", 2))
        self.assertEqual(self.client.get(reverse("business_report", args=["customer_outstanding"])).status_code, 403)

    def test_cross_role_requests_and_admin_ledger_protection(self):
        category = Category.objects.create(name="C")
        product = Product.objects.create(sku="P", name="P", category=category)
        supplier = Supplier.objects.create(name="S", contact="S")
        warehouse = Warehouse.objects.create(name="A")
        purchase = Purchase.objects.create(reference="SECRET-PO", supplier=supplier, warehouse=warehouse, purchase_date=date(2026, 1, 1))
        PurchaseLine.objects.create(purchase=purchase, product=product, quantity=2, unit_cost=Decimal("1.00"))
        self.action("purchase", purchase, "receive")
        event = StockMovement.objects.get()
        sales = User.objects.create_user("seller")
        Group.objects.create(name="sales").user_set.add(sales)
        self.client.force_login(sales)
        self.assertEqual(self.client.get(reverse("purchase_detail", args=[purchase.pk])).status_code, 302)
        self.assertEqual(self.client.post(reverse("payment_create"), {"reference": "FORGED", "purchase": purchase.pk,
                         "amount": "1.00", "payment_date": "2026-01-02"}).status_code, 302)
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(self.client.get(reverse("business_report", args=["supplier_outstanding"])).status_code, 403)
        page = self.client.get(reverse("stockmovement_detail", args=[event.pk]))
        self.assertNotContains(page, "SECRET-PO")
        root = User.objects.create_superuser("root", "root@example.invalid", "test")
        self.client.force_login(root)
        balance = StockBalance.objects.get()
        for route in ("admin:core_stockbalance_change", "admin:core_stockbalance_delete"):
            self.assertEqual(self.client.post(reverse(route, args=[balance.pk]), {"on_hand": 200}).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:core_stockbalance_add"), {}).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:core_stockmovement_add"), {}).status_code, 403)
        balance.refresh_from_db()
        self.assertEqual(balance.on_hand, 2)
        for route in ("admin:core_stockmovement_change", "admin:core_stockmovement_delete"):
            self.assertEqual(self.client.post(reverse(route, args=[event.pk]), {"quantity_change": 100}).status_code, 403)
        event.refresh_from_db()
        self.assertEqual(event.quantity_change, 2)

    def test_decimal_tenths_settle_exactly(self):
        category = Category.objects.create(name="C")
        product = Product.objects.create(sku="TENTHS", name="T", category=category)
        supplier = Supplier.objects.create(name="S", contact="S")
        warehouse = Warehouse.objects.create(name="A")
        purchase = Purchase.objects.create(reference="EXACT", supplier=supplier, warehouse=warehouse, purchase_date=date(2026, 1, 1))
        PurchaseLine.objects.create(purchase=purchase, product=product, quantity=3, unit_cost=Decimal("0.10"))
        self.action("purchase", purchase, "receive")
        for reference, amount in (("P1", "0.10"), ("P2", "0.20")):
            payment = Payment.objects.create(reference=reference, purchase=purchase, amount=Decimal(amount), payment_date=date(2026, 1, 2))
            self.action("payment", payment, "post")
            payment.refresh_from_db()
            self.assertEqual(payment.status, "posted")
        self.assertContains(self.client.get(reverse("purchase_detail", args=[purchase.pk])), "0.3000")
        extra = Payment.objects.create(reference="P3", purchase=purchase, amount=Decimal("0.01"), payment_date=date(2026, 1, 2))
        self.action("payment", extra, "post")
        extra.refresh_from_db()
        self.assertEqual(extra.status, "draft")

    def test_report_limits_do_not_return_partial_aggregates(self):
        category = Category.objects.create(name="C")
        warehouse = Warehouse.objects.create(name="A")
        customer = Customer.objects.create(name="C", contact="C")
        Product.objects.bulk_create([Product(sku=f"B{i}", name=f"Item {i}", category=category) for i in range(101)])
        StockBalance.objects.bulk_create([StockBalance(product=product, warehouse=warehouse, on_hand=1)
                                          for product in Product.objects.all()])
        response = self.client.get(reverse("business_report", args=["stock_by_product_and_warehouse"]))
        self.assertEqual((response.status_code, len(response.context["rows"]), response.context["more"]), (200, 100, True))
        SalesOrder.objects.bulk_create([SalesOrder(reference=f"LIMIT-{i}", customer=customer, warehouse=warehouse,
                                       order_date=date(2026, 1, 1), status="confirmed") for i in range(1001)])
        response = self.client.get(reverse("business_report", args=["confirmed_sales_by_month"]))
        self.assertEqual(response.status_code, 400)
        self.assertIn("1,000-record limit", response.content.decode())


class SQLiteRaceTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user("worker")
        Group.objects.create(name="manager").user_set.add(self.user)
        self.clients = [Client(), Client()]
        for client in self.clients:
            client.force_login(self.user)
        category = Category.objects.create(name="C")
        self.product = Product.objects.create(sku="X", name="X", category=category)
        self.warehouse = Warehouse.objects.create(name="A")
        self.customer = Customer.objects.create(name="C", contact="C")
        supplier = Supplier.objects.create(name="S", contact="S")
        purchase = Purchase.objects.create(reference="PO", supplier=supplier, warehouse=self.warehouse, purchase_date=date(2026, 1, 1))
        PurchaseLine.objects.create(purchase=purchase, product=self.product, quantity=7, unit_cost=Decimal("1.00"))
        self.clients[0].post(reverse("purchase_transition", kwargs={"pk": purchase.pk, "action": "receive"}), {"revision": 0})

    def compete(self, entity, objects, action):
        barrier = Barrier(2)
        def run(index):
            close_old_connections()
            connection.ensure_connection()
            identifier = id(connection.connection)
            barrier.wait(timeout=10)
            result = self.clients[index].post(reverse(entity + "_transition", kwargs={"pk": objects[index].pk, "action": action}), {"revision": 0})
            close_old_connections()
            return identifier, result.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, range(2)))
        self.assertNotEqual(results[0][0], results[1][0])
        self.assertTrue(all(status in (302, 503) for _, status in results), results)

    def test_competing_sales_and_payments(self):
        self.assertTrue(Path(connection.settings_dict["NAME"]).is_file(), "the race test requires a file-backed SQLite database")
        orders = [SalesOrder.objects.create(reference=f"S{i}", customer=self.customer, warehouse=self.warehouse,
                  order_date=date(2026, 1, 2)) for i in range(2)]
        for order in orders:
            SalesOrderLine.objects.create(sales_order=order, product=self.product, quantity=4, unit_price=Decimal("2.50"))
        self.compete("salesorder", orders, "confirm")
        self.assertEqual(SalesOrder.objects.filter(status="confirmed").count(), 1)
        self.assertEqual(StockBalance.objects.get().on_hand, 3)
        self.assertEqual(StockMovement.objects.count(), 2)
        winner = SalesOrder.objects.get(status="confirmed")
        payments = [Payment.objects.create(reference=f"P{i}", sales_order=winner, amount=Decimal("6.00"),
                    payment_date=date(2026, 1, 3)) for i in range(2)]
        self.compete("payment", payments, "post")
        self.assertEqual(Payment.objects.filter(status="posted").count(), 1)
        self.assertEqual(sum(Payment.objects.filter(status="posted").values_list("amount", flat=True)), Decimal("6.00"))
        self.assertEqual(AppforgeTransitionAudit.objects.count(), 3)
