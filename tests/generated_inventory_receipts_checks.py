"""Generated app receipt tests: access, stock update and rollback."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Supplier, Product, Receipt, ReceiptLine


class InventoryReceiptTests(TestCase):
    def test_receive_updates_stock_once_and_rejects_empty_or_unauthorized(self):
        manager = User.objects.create_user('manager', password='test')
        clerk = User.objects.create_user('clerk', password='test')
        Group.objects.create(name='inventory_manager').user_set.add(manager)
        Group.objects.create(name='receiving_clerk').user_set.add(clerk)
        supplier = Supplier.objects.create(name='Supplier')
        product = Product.objects.create(sku='SKU1', name='Boxes', on_hand=3)
        receipt = Receipt.objects.create(reference='R1', supplier=supplier)
        empty = Receipt.objects.create(reference='R2', supplier=supplier)
        ReceiptLine.objects.create(receipt=receipt, product=product, quantity=2)
        action = lambda r, rev: self.client.post(reverse('receipt_transition', kwargs={'pk':r.pk,'action':'receive'}), {'revision':rev})
        self.client.force_login(clerk)
        action(receipt, 0)
        receipt.refresh_from_db(); product.refresh_from_db()
        self.assertEqual((receipt.status, receipt.appforge_revision, product.on_hand), ('draft', 0, 3))
        self.client.force_login(manager)
        action(empty, 0)
        empty.refresh_from_db(); product.refresh_from_db()
        self.assertEqual((empty.status, empty.appforge_revision, product.on_hand), ('draft', 0, 3))
        action(receipt, 0)
        receipt.refresh_from_db(); product.refresh_from_db()
        self.assertEqual((receipt.status, receipt.appforge_revision, product.on_hand), ('received', 1, 5))
        action(receipt, 0)
        product.refresh_from_db(); self.assertEqual(product.on_hand, 5)
        line = ReceiptLine.objects.get(receipt=receipt)
        self.client.post(reverse('receiptline_update', args=[line.pk]), {'receipt':receipt.pk,'product':product.pk,'quantity':9})
        line.refresh_from_db(); product.refresh_from_db()
        self.assertEqual((line.quantity, product.on_hand), (2, 5))
