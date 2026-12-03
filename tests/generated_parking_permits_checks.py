"""Generated-app checks for parking permit applications."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Vehicle, PermitType, PermitApplication


class ParkingPermitTests(TestCase):
    def test_application_and_cross_account_boundaries(self):
        first = User.objects.create_user('applicant_a', password='test')
        second = User.objects.create_user('applicant_b', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='applicant').user_set.add(first, second)
        Group.objects.create(name='permit_manager').user_set.add(manager)
        permit = PermitType.objects.create(name='Resident', category='resident')
        self.client.force_login(first)
        self.assertEqual(self.client.post(reverse('vehicle_create'), {'registration':'A1'}).status_code, 302)
        vehicle = Vehicle.objects.get()
        data = {'vehicle':vehicle.pk, 'permit_type':permit.pk, 'start_date':'2026-02-03', 'end_date':'2026-02-01'}
        self.assertContains(self.client.post(reverse('permitapplication_create'), data), 'End date must be on or after start date.')
        self.assertFalse(PermitApplication.objects.exists())
        data['end_date'] = '2026-02-04'
        self.assertEqual(self.client.post(reverse('permitapplication_create'), data).status_code, 302)
        application = PermitApplication.objects.get()
        action = lambda name, revision: self.client.post(reverse('permitapplication_transition', kwargs={'pk':application.pk,'action':name}), {'revision':revision})
        self.client.force_login(second)
        self.assertNotIn(application, list(self.client.get(reverse('permitapplication_list')).context['object_list']))
        self.assertNotIn(application, list(self.client.get(reverse('permitapplication_list'), {'q':'A1'}).context['object_list']))
        self.assertEqual(self.client.get(reverse('permitapplication_detail', args=[application.pk])).status_code, 404)
        form = self.client.get(reverse('permitapplication_create')).context['form']
        self.assertNotIn(vehicle, form.fields['vehicle'].queryset)
        self.assertEqual(self.client.post(reverse('permitapplication_create'), data).status_code, 200)
        self.assertEqual(PermitApplication.objects.count(), 1)
        self.assertEqual(action('submit',0).status_code, 404)
        self.client.force_login(first)
        action('approve',0)
        application.refresh_from_db(); self.assertEqual(application.status, 'draft')
        action('submit',0)
        application.refresh_from_db(); self.assertEqual((application.status,application.appforge_revision),('submitted',1))
        self.client.post(reverse('permitapplication_update', args=[application.pk]), {**data, 'end_date':'2027-01-01'})
        application.refresh_from_db(); self.assertEqual(str(application.end_date), '2026-02-04')
        self.client.force_login(manager)
        action('approve',0)
        application.refresh_from_db(); self.assertEqual((application.status,application.appforge_revision),('submitted',1))
        action('approve',1)
        application.refresh_from_db(); self.assertEqual((application.status,application.appforge_revision),('approved',2))
