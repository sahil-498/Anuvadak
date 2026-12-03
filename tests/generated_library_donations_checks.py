"""Generated-app checks for library donation intake."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Donor, BookTitle, Donation


class LibraryDonationTests(TestCase):
    def test_intake_validation_and_edit_permission(self):
        intake = User.objects.create_user('intake', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='intake_staff').user_set.add(intake)
        Group.objects.create(name='collections_manager').user_set.add(manager)
        donor = Donor.objects.create(name='Sample donor')
        book = BookTitle.objects.create(title='Sample title')
        data = {'donor':donor.pk, 'book':book.pk, 'quantity':0, 'condition':'good', 'received_on':'2026-01-01'}
        self.client.force_login(intake)
        self.assertContains(self.client.post(reverse('donation_create'), data), 'Quantity must be at least one.')
        self.assertFalse(Donation.objects.exists())
        data['quantity'] = 2
        self.assertEqual(self.client.post(reverse('donation_create'), data).status_code, 302)
        donation = Donation.objects.get()
        self.client.post(reverse('donation_update', args=[donation.pk]), {**data, 'quantity':3})
        donation.refresh_from_db(); self.assertEqual(donation.quantity, 2)
        self.client.force_login(manager)
        self.assertEqual(self.client.post(reverse('donation_update', args=[donation.pk]), {**data, 'quantity':3}).status_code, 302)
        donation.refresh_from_db(); self.assertEqual(donation.quantity, 3)
