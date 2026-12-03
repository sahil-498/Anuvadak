"""Generated laundry customer binding and related invoice checks."""
from django.contrib.auth.models import Group, User
from django.test import Client, TestCase
from django.urls import reverse
from core.models import Customer, Service, Order, Invoice


class LaundryAccountScopeTests(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser('root', password='test', email='root@example.test')
        self.staff = User.objects.create_user('staff', password='test', is_staff=True)
        self.a = User.objects.create_user('a', password='test', is_staff=True)
        self.b = User.objects.create_user('b', password='test', is_staff=True)
        self.unlinked = User.objects.create_user('unlinked', password='test')
        Group.objects.get_or_create(name='staff')[0].user_set.add(self.staff)
        Group.objects.get_or_create(name='customer')[0].user_set.add(self.a, self.b, self.unlinked)
        self.service = Service.objects.create(name='Wash', service_type='Wash', price='10.00')
        self.client.force_login(self.staff)
        for name in ('Alice', 'Bob'):
            self.assertEqual(self.client.post(reverse('customer_create'), {'full_name': name, 'email': name.lower()+'@example.test',
                'membership_type': 'Standard', 'appforge_account': self.a.pk}).status_code, 302)
        self.customers = [Customer.objects.get(full_name='Alice'), Customer.objects.get(full_name='Bob')]
        for customer in self.customers:
            self.assertIsNone(customer.appforge_account_id)
            response = self.client.post(reverse('order_create'), {'customer': customer.pk, 'service': self.service.pk,
                'status': 'Pending', 'order_date': '2026-01-01T12:00', 'notes': customer.full_name+' private'})
            self.assertEqual(response.status_code, 302)
            order = Order.objects.get(customer=customer)
            response = self.client.post(reverse('invoice_create'), {'order': order.pk, 'amount': '10.00',
                'issued_on': '2026-01-01'})
            self.assertEqual(response.status_code, 302)
        self.client.force_login(self.root)
        for customer, user in zip(self.customers, [self.a, self.b]):
            response = self.client.post(reverse('admin:core_customer_change', args=[customer.pk]),
                {'full_name': customer.full_name, 'email': customer.email, 'membership_type': 'Standard',
                 'appforge_account': user.pk, '_save': 'Save'})
            self.assertEqual(response.status_code, 302)
            customer.refresh_from_db(); self.assertEqual(customer.appforge_account_id, user.pk)
        self.client = Client()

    def test_customer_own_records_only_and_read_only(self):
        for user, own, other in [(self.a, self.customers[0], self.customers[1]), (self.b, self.customers[1], self.customers[0])]:
            self.client = Client(); self.client.force_login(user)
            records = [('customer', own, other), ('order', Order.objects.get(customer=own), Order.objects.get(customer=other)),
                       ('invoice', Invoice.objects.get(order__customer=own), Invoice.objects.get(order__customer=other))]
            for name, good, bad in records:
                listing = self.client.get(reverse(name + '_list'))
                self.assertIn(good, list(listing.context['object_list']))
                self.assertNotIn(bad, list(listing.context['object_list']))
                self.assertNotIn(bad, list(self.client.get(reverse(name + '_list'), {'q': other.full_name}).context['object_list']))
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[good.pk])).status_code, 200)
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[bad.pk])).status_code, 404)
                self.assertRedirects(self.client.post(reverse(name + '_update', args=[good.pk]), {}), reverse('dashboard'))
            self.assertRedirects(self.client.post(reverse('order_create'), {'customer': other.pk, 'service': self.service.pk}), reverse('dashboard'))
            self.assertEqual(Order.objects.count(), 2)
            self.assertNotContains(self.client.get(reverse('service_detail', args=[self.service.pk])), other.full_name)
            self.client.post(reverse('admin:core_customer_change', args=[other.pk]), {'appforge_account': user.pk})
            other.refresh_from_db(); self.assertNotEqual(other.appforge_account_id, user.pk)

    def test_unlinked_empty_staff_can_select_and_binding_is_unique(self):
        self.client.force_login(self.unlinked)
        for name in ('customer', 'order', 'invoice'):
            self.assertEqual(list(self.client.get(reverse(name + '_list')).context['object_list']), [])
        self.assertEqual(self.client.get(reverse('customer_detail', args=[self.customers[0].pk])).status_code, 404)
        self.client.force_login(self.staff)
        choices = self.client.get(reverse('order_create')).context['form'].fields['customer'].queryset
        self.assertEqual(set(choices), set(self.customers))
        self.client.post(reverse('customer_update', args=[self.customers[0].pk]), {'full_name': 'Alice',
            'email': 'alice@example.test', 'membership_type': 'Standard', 'appforge_account': self.b.pk})
        self.customers[0].refresh_from_db(); self.assertEqual(self.customers[0].appforge_account_id, self.a.pk)
        self.client.force_login(self.root)
        other = self.customers[1]
        response = self.client.post(reverse('admin:core_customer_change', args=[other.pk]),
            {'full_name': other.full_name, 'email': other.email, 'membership_type': 'Standard',
             'appforge_account': self.a.pk, '_save': 'Save'})
        self.assertEqual(response.status_code, 200)
        other.refresh_from_db(); self.assertEqual(other.appforge_account_id, self.b.pk)
