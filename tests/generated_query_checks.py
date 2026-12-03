from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.models import Order, OrderLine, Product


class QueryMeasurements(TestCase):
    def test_counts(self):
        user = User.objects.create_superuser('root', 'root@example.invalid', 'test')
        self.client.force_login(user)
        product = Product.objects.create(name='Pencil', stock=20)

        def add(number):
            order = Order.objects.create(reference=str(number), placed_on=date(2026, 1, 1), status='confirmed')
            OrderLine.objects.create(order=order, product=product, quantity=2, unit_price=Decimal('1.25'))
            return order

        order = add(1)
        def measure():
            counts = []
            for route in (reverse('orderline_list'), reverse('order_detail', args=[order.pk]),
                          reverse('order_list'), reverse('business_report', args=['monthly_sales'])):
                with CaptureQueriesContext(connection) as captured:
                    response = self.client.get(route)
                    self.assertEqual(response.status_code, 200)
                counts.append(len(captured))
            return counts
        one = measure()
        for number in range(2, 9):
            add(number)
        many = measure()
        print('QUERY_COUNTS one=', one, 'eight=', many)
        self.assertEqual(many, one, 'query counts should not grow per displayed record')
        self.assertEqual(self.client.get(reverse('business_report', args=['monthly_sales'])).context['rows'][0][1], Decimal('20.0000'))
