from datetime import date
from decimal import Decimal
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Order, OrderLine, Product


class ScopedQueryChecks(TestCase):
    def test_list_and_calculated_report_use_scoped_related_rows(self):
        first = User.objects.create_user('first')
        other = User.objects.create_user('other')
        role = Group.objects.create(name='sales')
        role.user_set.add(first, other)
        self.client.force_login(first)
        visible = Product.objects.create(name='VISIBLE', stock=10, appforge_owner=first)
        hidden = Product.objects.create(name='HIDDEN', stock=10, appforge_owner=other)
        order = Order.objects.create(reference='OWN', placed_on=date(2026, 1, 1), status='confirmed', appforge_owner=first)
        foreign = Order.objects.create(reference='OTHER', placed_on=date(2026, 1, 1), status='confirmed', appforge_owner=other)
        OrderLine.objects.create(order=order, product=visible, quantity=1, unit_price=Decimal('1.00'), appforge_owner=first)
        OrderLine.objects.create(order=order, product=hidden, quantity=1, unit_price=Decimal('2.00'), appforge_owner=first)
        OrderLine.objects.create(order=order, product=visible, quantity=1, unit_price=Decimal('50.00'), appforge_owner=other)
        OrderLine.objects.create(order=foreign, product=hidden, quantity=1, unit_price=Decimal('70.00'), appforge_owner=other)
        response = self.client.get(reverse('orderline_list'))
        self.assertContains(response, 'VISIBLE')
        self.assertNotContains(response, 'HIDDEN')
        report = self.client.get(reverse('business_report', args=['monthly_sales']))
        self.assertEqual(report.context['rows'][0][1], Decimal('3.0000'))
        detail = self.client.get(reverse('order_detail', args=[order.pk]))
        self.assertNotContains(detail, 'HIDDEN')
        self.assertNotContains(detail, '50.00')
        url = reverse('orderline_create') + f'?parent_field=order&parent_id={foreign.pk}'
        self.assertEqual(self.client.get(url).status_code, 404)
        response = self.client.post(url, {'order': order.pk, 'product': visible.pk,
                                          'quantity': 1, 'unit_price': '1.00'})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(OrderLine.objects.count(), 4)
