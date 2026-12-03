"""Copied into the generated project for isolated workflow checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Supplier, SupplyItem, Requisition


class PurchaseRequisitionTests(TestCase):
    def setUp(self):
        self.first = User.objects.create_user('requester_a', password='test')
        self.second = User.objects.create_user('requester_b', password='test')
        self.manager = User.objects.create_user('buyer', password='test')
        requesters = Group.objects.create(name='requester')
        requesters.user_set.add(self.first, self.second)
        Group.objects.create(name='purchasing_manager').user_set.add(self.manager)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.post(reverse('supplier_create'), {'name': 'Example supplier'}).status_code, 302)
        self.supplier = Supplier.objects.get()
        self.assertEqual(self.client.post(reverse('supplyitem_create'), {
            'supplier': self.supplier.pk, 'name': 'Printer paper', 'supplier_code': 'PAPER01'
        }).status_code, 302)
        self.item = SupplyItem.objects.get()

    def action(self, obj, action, revision):
        return self.client.post(reverse('requisition_transition', kwargs={'pk': obj.pk, 'action': action}), {'revision': revision})

    def test_request_submission_approval_and_isolation(self):
        self.client.force_login(self.first)
        invalid = self.client.post(reverse('requisition_create'), {'item': self.item.pk, 'quantity': 0})
        self.assertContains(invalid, 'Quantity must be at least one.')
        self.assertFalse(Requisition.objects.exists())
        self.assertEqual(self.client.post(reverse('requisition_create'), {'item': self.item.pk, 'quantity': 2}).status_code, 302)
        request = Requisition.objects.get()
        self.assertEqual((request.status, request.appforge_owner_id), ('draft', self.first.pk))
        self.action(request, 'approve', 0)
        request.refresh_from_db()
        self.assertEqual((request.status, request.appforge_revision), ('draft', 0))
        self.client.force_login(self.manager)
        self.action(request, 'approve', 0)
        request.refresh_from_db()
        self.assertEqual((request.status, request.appforge_revision), ('draft', 0))
        self.client.force_login(self.second)
        self.assertNotIn(request, list(self.client.get(reverse('requisition_list')).context['object_list']))
        self.assertNotIn(request, list(self.client.get(reverse('requisition_list'), {'q': 'PAPER01'}).context['object_list']))
        for view in ('detail', 'update', 'delete'):
            self.assertEqual(self.client.get(reverse('requisition_'+view, args=[request.pk])).status_code, 404)
        self.assertEqual(self.action(request, 'submit', 0).status_code, 404)
        self.client.force_login(self.first)
        self.action(request, 'submit', 0)
        request.refresh_from_db()
        self.assertEqual((request.status, request.appforge_revision), ('submitted', 1))
        self.client.post(reverse('requisition_update', args=[request.pk]), {'item': self.item.pk, 'quantity': 99})
        request.refresh_from_db()
        self.assertEqual(request.quantity, 2)
        self.action(request, 'approve', 1)
        request.refresh_from_db()
        self.assertEqual((request.status, request.appforge_revision), ('submitted', 1))
        self.client.force_login(self.manager)
        self.action(request, 'approve', 0)
        request.refresh_from_db()
        self.assertEqual((request.status, request.appforge_revision), ('submitted', 1))
        self.action(request, 'approve', 1)
        request.refresh_from_db()
        self.assertEqual((request.status, request.appforge_revision), ('approved', 2))
