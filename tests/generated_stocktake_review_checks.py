"""Generated stocktake review workflow and access checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import StockItem, CountSession, CountLine


class StocktakeReviewTests(TestCase):
    def test_count_review_and_counter_isolation(self):
        first = User.objects.create_user('counter_a', password='test')
        second = User.objects.create_user('counter_b', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='counter').user_set.add(first, second)
        Group.objects.create(name='stocktake_manager').user_set.add(manager)
        item = StockItem.objects.create(sku='ST-1', name='Staples')
        session = CountSession.objects.create(
            label='Annual count', physical_count_area='Receiving bay', counted_on='2026-01-01',
        )
        data = {'session': session.pk, 'item': item.pk, 'quantity': -1, 'notes': 'Shelf A'}
        self.client.force_login(first)
        self.assertContains(self.client.post(reverse('countline_create'), data), 'Count cannot be negative.')
        self.assertFalse(CountLine.objects.exists())
        data['quantity'] = 4
        self.assertEqual(self.client.post(reverse('countline_create'), data).status_code, 302)
        line = CountLine.objects.get()
        def transition(action, revision):
            return self.client.post(reverse('countline_transition', kwargs={'pk': line.pk, 'action': action}), {'revision': revision})
        self.client.force_login(manager)
        transition('review', 0)
        line.refresh_from_db(); self.assertEqual((line.status, line.appforge_revision), ('draft', 0))
        self.client.force_login(second)
        self.assertNotIn(line, list(self.client.get(reverse('countline_list')).context['object_list']))
        self.assertNotIn(line, list(self.client.get(reverse('countline_list'), {'q': 'Shelf A'}).context['object_list']))
        self.assertEqual(self.client.get(reverse('countline_detail', args=[line.pk])).status_code, 404)
        self.assertEqual(transition('submit', 0).status_code, 404)
        self.client.force_login(first)
        transition('submit', 0)
        line.refresh_from_db(); self.assertEqual((line.status, line.appforge_revision), ('submitted', 1))
        self.client.post(reverse('countline_update', args=[line.pk]), {**data, 'quantity': 99})
        line.refresh_from_db(); self.assertEqual(line.quantity, 4)
        transition('review', 1)
        line.refresh_from_db(); self.assertEqual((line.status, line.appforge_revision), ('submitted', 1))
        self.client.force_login(manager)
        transition('review', 0)
        line.refresh_from_db(); self.assertEqual((line.status, line.appforge_revision), ('submitted', 1))
        transition('review', 1)
        line.refresh_from_db(); self.assertEqual((line.status, line.appforge_revision), ('reviewed', 2))
