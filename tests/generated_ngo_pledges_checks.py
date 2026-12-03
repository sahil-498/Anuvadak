"""Generated NGO pledge records and staff permission checks."""
from decimal import Decimal
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Donor, Campaign, Pledge


class NgoPledgeTests(TestCase):
    def test_record_and_close_pledge_with_direct_denials(self):
        coordinator = User.objects.create_user('coordinator', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='pledge_coordinator').user_set.add(coordinator)
        Group.objects.create(name='fundraising_manager').user_set.add(manager)
        donor = Donor.objects.create(name='Sample donor', reference='D-1')
        campaign = Campaign.objects.create(title='Sample campaign')
        data = {'donor': donor.pk, 'campaign': campaign.pk, 'amount': '0', 'currency': 'INR', 'due_on': '2026-12-01'}
        self.client.force_login(coordinator)
        self.assertContains(self.client.post(reverse('pledge_create'), data), 'Amount must be at least 0.01.')
        self.assertFalse(Pledge.objects.exists())
        data['amount'] = '100.00'
        self.assertEqual(self.client.post(reverse('pledge_create'), data).status_code, 302)
        pledge = Pledge.objects.get()
        def transition(action, revision):
            return self.client.post(reverse('pledge_transition', kwargs={'pk': pledge.pk, 'action': action}), {'revision': revision})
        transition('record_fulfilled', 0)
        pledge.refresh_from_db(); self.assertEqual((pledge.status, pledge.appforge_revision), ('open', 0))
        self.client.force_login(manager)
        transition('record_fulfilled', 1)
        pledge.refresh_from_db(); self.assertEqual((pledge.status, pledge.appforge_revision), ('open', 0))
        transition('record_fulfilled', 0)
        pledge.refresh_from_db(); self.assertEqual((pledge.status, pledge.appforge_revision), ('recorded_fulfilled', 1))
        transition('cancel', 1)
        pledge.refresh_from_db(); self.assertEqual((pledge.status, pledge.appforge_revision), ('recorded_fulfilled', 1))
        self.client.post(reverse('pledge_update', args=[pledge.pk]), {**data, 'amount': '999.00'})
        pledge.refresh_from_db(); self.assertEqual(pledge.amount, Decimal('100.00'))
        outsider = User.objects.create_user('outsider', password='test'); self.client.force_login(outsider)
        for url in (reverse('pledge_list'), reverse('pledge_detail', args=[pledge.pk])):
            self.assertContains(self.client.get(url, follow=True), "You don&#x27;t have permission to do that.", html=False)
