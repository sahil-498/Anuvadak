"""Generated warehouse picking workflow and staff permission checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import StockItem, PickOrder, PickLine


class WarehousePickingTests(TestCase):
    def test_pick_validation_uniqueness_and_direct_delete_denial(self):
        picker = User.objects.create_user('picker', password='test')
        Group.objects.create(name='picker').user_set.add(picker)
        item = StockItem.objects.create(sku='SKU-1', name='Box', location='A1')
        order = PickOrder.objects.create(reference='ORDER-1', destination='Example site')
        data = {'order': order.pk, 'item': item.pk, 'quantity': 0}
        self.client.force_login(picker)
        self.assertContains(self.client.post(reverse('pickline_create'), data), 'Quantity must be at least one.')
        self.assertFalse(PickLine.objects.exists())
        data['quantity'] = 2
        self.assertEqual(self.client.post(reverse('pickline_create'), data).status_code, 302)
        line = PickLine.objects.get()
        self.client.post(reverse('pickline_create'), data)
        self.assertEqual(PickLine.objects.count(), 1)
        denied = self.client.post(reverse('pickline_delete', args=[line.pk]), follow=True)
        self.assertContains(denied, "You don&#x27;t have permission to do that.", html=False)
        self.assertTrue(PickLine.objects.filter(pk=line.pk).exists())
        action = reverse('pickline_transition', kwargs={'pk': line.pk, 'action': 'mark_picked'})
        self.client.post(action, {'revision': 0})
        line.refresh_from_db(); self.assertEqual((line.status, line.appforge_revision), ('picked', 1))
        self.client.post(action, {'revision': 1})
        line.refresh_from_db(); self.assertEqual((line.status, line.appforge_revision), ('picked', 1))
        self.client.post(reverse('pickline_update', args=[line.pk]), {**data, 'quantity': 99})
        line.refresh_from_db(); self.assertEqual(line.quantity, 2)
        outsider = User.objects.create_user('outsider', password='test')
        self.client.force_login(outsider)
        for url in (reverse('pickline_list'), reverse('pickline_detail', args=[line.pk])):
            self.assertContains(self.client.get(url, follow=True), "You don&#x27;t have permission to do that.", html=False)
