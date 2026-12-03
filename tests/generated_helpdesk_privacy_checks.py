"""Generated helpdesk checks: creator ownership and staff access."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Customer, Category, Ticket


class HelpdeskPrivacyTests(TestCase):
    def test_customer_created_ticket_is_private_and_staff_can_read(self):
        first = User.objects.create_user('customer_a', password='test')
        second = User.objects.create_user('customer_b', password='test')
        agent = User.objects.create_user('support_agent', password='test')
        customers = Group.objects.create(name='customer')
        customers.user_set.add(first, second)
        Group.objects.create(name='agent').user_set.add(agent)
        category = Category.objects.create(name='Technical')
        self.client.force_login(first)
        self.assertEqual(self.client.post(reverse('customer_create'), {'full_name':'Customer A','email':'a@example.test'}).status_code, 302)
        customer = Customer.objects.get()
        data = {'title':'Private A', 'status':'Open', 'priority':'Medium', 'customer':customer.pk,
                'category':category.pk, 'created_on':'2026-01-01T10:00'}
        self.assertEqual(self.client.post(reverse('ticket_create'), data).status_code, 302)
        ticket = Ticket.objects.get()
        self.client.force_login(second)
        self.assertNotIn(customer, list(self.client.get(reverse('customer_list')).context['object_list']))
        self.assertNotIn(ticket, list(self.client.get(reverse('ticket_list')).context['object_list']))
        self.assertNotIn(ticket, list(self.client.get(reverse('ticket_list'), {'q':'Private A'}).context['object_list']))
        self.assertEqual(self.client.get(reverse('ticket_detail', args=[ticket.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('customer_detail', args=[customer.pk])).status_code, 404)
        form = self.client.get(reverse('ticket_create')).context['form']
        self.assertNotIn(customer, form.fields['customer'].queryset)
        self.assertEqual(self.client.post(reverse('ticket_create'), data).status_code, 200)
        self.assertEqual(Ticket.objects.count(), 1)
        self.client.force_login(agent)
        self.assertEqual(self.client.get(reverse('ticket_detail', args=[ticket.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('customer_detail', args=[customer.pk])).status_code, 200)

    def test_staff_created_ticket_is_not_mistaken_for_customer_owned(self):
        customer_user = User.objects.create_user('customer', password='test')
        agent = User.objects.create_user('agent', password='test')
        Group.objects.create(name='customer').user_set.add(customer_user)
        Group.objects.create(name='agent').user_set.add(agent)
        customer = Customer.objects.create(full_name='Customer', email='b@example.test', appforge_owner=customer_user)
        category = Category.objects.create(name='Billing')
        self.client.force_login(agent)
        data = {'title':'Staff created', 'status':'Open', 'priority':'Medium', 'customer':customer.pk,
                'category':category.pk, 'created_on':'2026-01-01T10:00'}
        self.assertEqual(self.client.post(reverse('ticket_create'), data).status_code, 302)
        ticket = Ticket.objects.get()
        self.client.force_login(customer_user)
        self.assertEqual(self.client.get(reverse('ticket_detail', args=[ticket.pk])).status_code, 404)
