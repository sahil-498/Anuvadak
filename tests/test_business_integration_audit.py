"""Focused generated sales-app HTTP checks; uses the suite's child isolation."""
import json
import subprocess
import sys
from pathlib import Path

from generator import generate
from generator.spec_schema import AppSpec


def test_sales_http_roles_forms_and_calculation_visibility(tmp_path):
    root = Path(__file__).resolve().parent.parent
    spec = AppSpec.model_validate(json.loads((root / "examples/sales_inventory.json").read_text(encoding="utf-8")))
    project = generate.generate_project(spec, tmp_path / "sales", base_dir=tmp_path)
    (project / "core/tests/test_audit.py").write_text('''
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Order, OrderLine, Product

class SalesAudit(TestCase):
    def setUp(self):
        self.sales = User.objects.create_user("salesperson")
        self.sales.groups.add(Group.objects.create(name="sales"))
        self.unassigned = User.objects.create_user("unassigned")
        self.admin = User.objects.create_superuser("administrator", password="synthetic")
        self.client.force_login(self.sales)

    def test_http_flow_and_access(self):
        page = self.client.get(reverse("order_create"))
        self.assertEqual(set(page.context["form"].fields), {"reference", "placed_on"})
        invalid = self.client.post(reverse("product_create"), {"name": "Pen", "stock": "-1"})
        self.assertContains(invalid, "Stock cannot be negative.")
        self.assertEqual(self.client.post(reverse("product_create"), {"name": "Pen", "stock": "5"}).status_code, 302)
        self.assertEqual(self.client.post(reverse("order_create"), {"reference": "A", "placed_on": "2026-01-01", "status": "confirmed"}).status_code, 302)
        product, order = Product.objects.get(), Order.objects.get()
        self.assertEqual(order.status, "draft")
        page = self.client.get(reverse("order_detail", args=[order.pk]))
        self.assertContains(page, ">confirm</button>")
        self.assertNotContains(page, ">cancel</button>")
        invalid = self.client.post(reverse("orderline_create"), {"order": order.pk, "product": product.pk, "quantity": 0, "unit_price": "1.25"})
        self.assertContains(invalid, "Quantity must be positive.")
        self.assertEqual(self.client.post(reverse("orderline_create"), {"order": order.pk, "product": product.pk, "quantity": 2, "unit_price": "1.25"}).status_code, 302)
        order.refresh_from_db()
        self.assertContains(self.client.get(reverse("order_detail", args=[order.pk])), "2.5000")
        self.assertContains(self.client.get(reverse("order_list")), "2.5000")
        self.client.force_login(self.unassigned)
        for url in [reverse("product_list"), reverse("order_create"), reverse("order_detail", args=[order.pk]), reverse("orderline_create")]:
            self.assertRedirects(self.client.get(url), reverse("dashboard"))
        self.assertRedirects(self.client.post(reverse("order_transition", kwargs={"pk": order.pk, "action": "confirm"}), {"revision": order.appforge_revision}), reverse("dashboard"))
        for url, data in [
            (reverse("product_create"), {"name": "forbidden", "stock": 3}),
            (reverse("product_update", args=[product.pk]), {"name": "forbidden", "stock": 0}),
            (reverse("product_delete", args=[product.pk]), {}),
            (reverse("orderline_create"), {"order": order.pk, "product": product.pk, "quantity": 1, "unit_price": "1"}),
        ]:
            self.assertRedirects(self.client.post(url, data), reverse("dashboard"))
        order.refresh_from_db(); product.refresh_from_db()
        self.assertEqual((order.status, product.stock, OrderLine.objects.count()), ("draft", 5, 1))
        self.client.force_login(self.admin)
        self.assertEqual(self.admin.groups.count(), 0)
        self.assertContains(self.client.get(reverse("order_detail", args=[order.pk])), "Administrator")
        self.assertContains(self.client.get(reverse("order_detail", args=[order.pk])), "No assigned role")
        self.assertContains(self.client.get(reverse("order_detail", args=[order.pk])), ">confirm</button>")

    def test_line_calculation_visible_without_workflow(self):
        product = Product.objects.create(name="Pen", stock=5)
        order = Order.objects.create(reference="A", placed_on="2026-01-01")
        line = OrderLine.objects.create(order=order, product=product, quantity=2, unit_price="1.25")
        self.assertContains(self.client.get(reverse("orderline_detail", args=[line.pk])), "2.5000")

    def test_insufficient_stock_error_and_rollback(self):
        product = Product.objects.create(name="Pen", stock=1)
        order = Order.objects.create(reference="C", placed_on="2026-01-01")
        OrderLine.objects.create(order=order, product=product, quantity=2, unit_price="1")
        response = self.client.post(reverse("order_transition", kwargs={"pk": order.pk, "action": "confirm"}), {"revision": 0}, follow=True)
        self.assertContains(response, "There is not enough stock to complete this action.")
        order.refresh_from_db(); product.refresh_from_db()
        self.assertEqual((order.status, product.stock), ("draft", 1))

    def test_cancelled_order_calculation_visible_without_transition(self):
        product = Product.objects.create(name="Pen", stock=5)
        order = Order.objects.create(reference="B", placed_on="2026-01-01", status="cancelled")
        OrderLine.objects.create(order=order, product=product, quantity=2, unit_price="1.25")
        self.assertContains(self.client.get(reverse("order_detail", args=[order.pk])), "2.5000")
''', encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_audit", "--noinput", "-v", "2"],
                            cwd=project, env=generate._generated_project_env(), capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr


def test_scoped_navigation_roles_and_read_only_viewer(tmp_path):
    root = Path(__file__).resolve().parent.parent
    data = json.loads((root / "examples/sales_inventory.json").read_text(encoding="utf-8"))
    data["roles"].extend(["reader", "limited"])
    for entity in data["entities"]:
        if entity["name"] in ("Order", "OrderLine"):
            entity["permissions"]["reader"] = "r"
        if entity["name"] == "Order":
            entity["permissions"]["limited"] = "r"
    project = generate.generate_project(AppSpec.model_validate(data), tmp_path / "scoped", base_dir=tmp_path)
    (project / "core/tests/test_audit_scope.py").write_text('''
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Order, OrderLine, Product

class ScopeAudit(TestCase):
    def test_roles_guidance_and_navigation(self):
        sales = Group.objects.create(name="sales")
        reader = Group.objects.create(name="reader")
        limited = Group.objects.create(name="limited")
        extra = Group.objects.create(name="unrelated")
        user = User.objects.create_user("reader")
        user.groups.add(reader, sales, extra)
        self.client.force_login(user)
        order = Order.objects.create(reference="R", placed_on="2026-01-01")
        product = Product.objects.create(name="P", stock=5)
        OrderLine.objects.create(order=order, product=product, quantity=2, unit_price="1.25")
        page = self.client.get(reverse("order_detail", args=[order.pk]))
        self.assertContains(page, "Application roles: reader, sales")
        self.assertNotContains(page, "unrelated")
        self.assertContains(page, reverse("orderline_list"))
        self.assertContains(page, "Status changes through permitted actions")
        self.assertContains(page, "calculated, read-only")
        self.assertContains(page, ">confirm</button>")
        form = self.client.get(reverse("order_create"))
        self.assertContains(form, "Workflow status changes through permitted actions")
        self.assertContains(form, "Calculated values are read-only")
        user.groups.set([reader])
        page = self.client.get(reverse("order_detail", args=[order.pk]))
        self.assertContains(page, "2.5000")
        self.assertContains(page, "No actions are currently available")
        self.assertNotContains(page, ">confirm</button>")
        self.assertContains(page, reverse("orderline_list"))
        user.groups.set([limited])
        page = self.client.get(reverse("order_detail", args=[order.pk]))
        self.assertNotContains(page, reverse("orderline_list"))
        self.assertNotContains(page, "Order Lines")
        self.assertNotContains(page, "2.5000")
        user.groups.clear()
        self.assertContains(self.client.get(reverse("dashboard")), "No assigned role")
''', encoding="utf-8")
    result = subprocess.run([sys.executable, "manage.py", "test", "core.tests.test_audit_scope", "--noinput", "-v", "2"],
                            cwd=project, env=generate._generated_project_env(), capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
