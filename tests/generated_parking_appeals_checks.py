"""Generated parking appeal workflow and staff permission checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Vehicle, Violation, Appeal


class ParkingAppealTests(TestCase):
    def test_appeal_decision_and_direct_denials(self):
        clerk = User.objects.create_user('clerk', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='appeals_clerk').user_set.add(clerk)
        Group.objects.create(name='appeals_manager').user_set.add(manager)
        vehicle = Vehicle.objects.create(registration='TEST-1')
        violation = Violation.objects.create(reference='V-1', vehicle=vehicle, issued_on='2026-01-01', reason='Permit')
        data = {'violation': violation.pk, 'received_on': '2026-01-02', 'grounds': 'Permit was displayed.'}
        self.client.force_login(clerk)
        self.assertEqual(self.client.post(reverse('appeal_create'), data).status_code, 302)
        appeal = Appeal.objects.get()
        self.client.post(reverse('appeal_create'), data)
        self.assertEqual(Appeal.objects.count(), 1)
        def transition(action, revision):
            return self.client.post(reverse('appeal_transition', kwargs={'pk': appeal.pk, 'action': action}), {'revision': revision})
        transition('accept', 0)
        appeal.refresh_from_db(); self.assertEqual((appeal.status, appeal.appforge_revision), ('draft', 0))
        self.client.force_login(manager)
        transition('accept', 0)
        appeal.refresh_from_db(); self.assertEqual((appeal.status, appeal.appforge_revision), ('draft', 0))
        self.client.force_login(clerk)
        transition('submit', 0)
        appeal.refresh_from_db(); self.assertEqual((appeal.status, appeal.appforge_revision), ('submitted', 1))
        self.client.post(reverse('appeal_update', args=[appeal.pk]), {**data, 'grounds': 'Changed'})
        appeal.refresh_from_db(); self.assertEqual(appeal.grounds, 'Permit was displayed.')
        transition('accept', 1)
        appeal.refresh_from_db(); self.assertEqual((appeal.status, appeal.appforge_revision), ('submitted', 1))
        self.client.force_login(manager)
        transition('accept', 0)
        appeal.refresh_from_db(); self.assertEqual((appeal.status, appeal.appforge_revision), ('submitted', 1))
        transition('accept', 1)
        appeal.refresh_from_db(); self.assertEqual((appeal.status, appeal.appforge_revision), ('accepted', 2))
        outsider = User.objects.create_user('outsider', password='test'); self.client.force_login(outsider)
        for url in (reverse('appeal_list'), reverse('appeal_detail', args=[appeal.pk])):
            self.assertContains(self.client.get(url, follow=True), "You don&#x27;t have permission to do that.", html=False)
