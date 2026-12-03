"""Generated car-rental customer binding and read-only rental checks."""
from django.contrib.auth.models import Group, User
from django.test import Client, TestCase
from django.urls import reverse
from core.models import Car, Customer, Location, Rental


class CarRentalAccountScopeTests(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser('root', password='test', email='root@example.test')
        self.staff = User.objects.create_user('staff', password='test', is_staff=True)
        self.a = User.objects.create_user('a', password='test', is_staff=True)
        self.b = User.objects.create_user('b', password='test', is_staff=True)
        self.unlinked = User.objects.create_user('unlinked', password='test')
        Group.objects.get_or_create(name='staff')[0].user_set.add(self.staff)
        Group.objects.get_or_create(name='customer')[0].user_set.add(self.a, self.b, self.unlinked)
        self.car = Car.objects.create(make='Example', model='Model', year=2020, car_type='Sedan',
                                      license_plate='TEST1', status='Available')
        self.location = Location.objects.create(name='Example branch')
        self.client.force_login(self.staff)
        for name in ('Alice', 'Bob'):
            self.assertEqual(self.client.post(reverse('customer_create'), {'first_name': name, 'last_name': 'Private',
                'email': name.lower()+'@example.test', 'driver_license_number': name+'-LICENSE',
                'appforge_account': self.a.pk}).status_code, 302)
        self.customers = [Customer.objects.get(first_name='Alice'), Customer.objects.get(first_name='Bob')]
        for customer in self.customers:
            self.assertIsNone(customer.appforge_account_id)
            response = self.client.post(reverse('rental_create'), {'car': self.car.pk, 'customer': customer.pk,
                'pickup_location': self.location.pk, 'dropoff_location': self.location.pk,
                'start_date': '2026-01-01', 'end_date': '2026-01-02', 'total_cost': '50.00'})
            self.assertEqual(response.status_code, 302)
        self.client.force_login(self.root)
        for customer, user in zip(self.customers, [self.a, self.b]):
            response = self.client.post(reverse('admin:core_customer_change', args=[customer.pk]),
                {'first_name': customer.first_name, 'last_name': 'Private', 'email': customer.email,
                 'driver_license_number': customer.driver_license_number, 'appforge_account': user.pk, '_save': 'Save'})
            self.assertEqual(response.status_code, 302)
            customer.refresh_from_db(); self.assertEqual(customer.appforge_account_id, user.pk)
        self.client = Client()

    def test_customer_own_records_only_and_read_only(self):
        for user, own, other in [(self.a, self.customers[0], self.customers[1]), (self.b, self.customers[1], self.customers[0])]:
            self.client = Client(); self.client.force_login(user)
            for name, good, bad in [('customer', own, other), ('rental', Rental.objects.get(customer=own), Rental.objects.get(customer=other))]:
                listing = self.client.get(reverse(name + '_list'))
                self.assertIn(good, list(listing.context['object_list']))
                self.assertNotIn(bad, list(listing.context['object_list']))
                self.assertNotIn(bad, list(self.client.get(reverse(name + '_list'), {'q': other.first_name}).context['object_list']))
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[good.pk])).status_code, 200)
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[bad.pk])).status_code, 404)
                self.assertRedirects(self.client.post(reverse(name + '_update', args=[good.pk]), {}), reverse('dashboard'))
            self.assertRedirects(self.client.post(reverse('rental_create'), {'customer': other.pk, 'car': self.car.pk}), reverse('dashboard'))
            self.assertEqual(Rental.objects.count(), 2)
            self.assertNotContains(self.client.get(reverse('car_detail', args=[self.car.pk])), other.first_name)
            self.client.post(reverse('admin:core_customer_change', args=[other.pk]), {'appforge_account': user.pk})
            other.refresh_from_db(); self.assertNotEqual(other.appforge_account_id, user.pk)

    def test_unlinked_empty_staff_can_select_and_binding_is_unique(self):
        self.client.force_login(self.unlinked)
        for name in ('customer', 'rental'):
            self.assertEqual(list(self.client.get(reverse(name + '_list')).context['object_list']), [])
        self.assertEqual(self.client.get(reverse('customer_detail', args=[self.customers[0].pk])).status_code, 404)
        self.client.force_login(self.staff)
        choices = self.client.get(reverse('rental_create')).context['form'].fields['customer'].queryset
        self.assertEqual(set(choices), set(self.customers))
        self.client.force_login(self.root)
        other = self.customers[1]
        response = self.client.post(reverse('admin:core_customer_change', args=[other.pk]),
            {'first_name': other.first_name, 'last_name': 'Private', 'email': other.email,
             'driver_license_number': other.driver_license_number, 'appforge_account': self.a.pk, '_save': 'Save'})
        self.assertEqual(response.status_code, 200)
        other.refresh_from_db(); self.assertEqual(other.appforge_account_id, self.b.pk)
