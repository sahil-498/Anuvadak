"""Generated internal property offer review and agent isolation checks."""
from decimal import Decimal
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Property, Buyer, Offer


class PropertyOfferTests(TestCase):
    def test_offer_review_and_agent_isolation(self):
        first = User.objects.create_user('agent_a', password='test')
        second = User.objects.create_user('agent_b', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='agent').user_set.add(first, second)
        Group.objects.create(name='offer_manager').user_set.add(manager)
        property_record = Property.objects.create(reference='P-1', address='Sample address')
        buyer = Buyer.objects.create(name='Sample buyer')
        data = {'property': property_record.pk, 'buyer': buyer.pk, 'amount': '0',
                'currency': 'INR', 'received_on': '2026-01-01'}
        self.client.force_login(first)
        self.assertContains(self.client.post(reverse('offer_create'), data), 'Amount must be at least 0.01.')
        self.assertFalse(Offer.objects.exists())
        data['amount'] = '100.00'
        self.assertEqual(self.client.post(reverse('offer_create'), data).status_code, 302)
        offer = Offer.objects.get()
        def transition(action, revision):
            return self.client.post(reverse('offer_transition', kwargs={'pk': offer.pk, 'action': action}), {'revision': revision})
        self.client.force_login(manager)
        transition('accept', 0)
        offer.refresh_from_db(); self.assertEqual((offer.status, offer.appforge_revision), ('draft', 0))
        self.client.force_login(second)
        self.assertNotIn(offer, list(self.client.get(reverse('offer_list')).context['object_list']))
        self.assertNotIn(offer, list(self.client.get(reverse('offer_list'), {'q': 'Sample buyer'}).context['object_list']))
        self.assertEqual(self.client.get(reverse('offer_detail', args=[offer.pk])).status_code, 404)
        self.assertEqual(transition('submit', 0).status_code, 404)
        self.client.force_login(first)
        transition('submit', 0)
        offer.refresh_from_db(); self.assertEqual((offer.status, offer.appforge_revision), ('submitted', 1))
        self.client.post(reverse('offer_update', args=[offer.pk]), {**data, 'amount': '999.00'})
        offer.refresh_from_db(); self.assertEqual(offer.amount, Decimal('100.00'))
        transition('accept', 1)
        offer.refresh_from_db(); self.assertEqual((offer.status, offer.appforge_revision), ('submitted', 1))
        self.client.force_login(manager)
        transition('accept', 0)
        offer.refresh_from_db(); self.assertEqual((offer.status, offer.appforge_revision), ('submitted', 1))
        transition('accept', 1)
        offer.refresh_from_db(); self.assertEqual((offer.status, offer.appforge_revision), ('accepted_internally', 2))
