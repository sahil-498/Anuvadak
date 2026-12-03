"""Run inside the generated warehouse damage reporting app."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import StockItem, Location, DamageReport


class DamageReportTests(TestCase):
    def test_report_review_and_private_reporter_access(self):
        reporter = User.objects.create_user('reporter_a', password='test')
        other = User.objects.create_user('reporter_b', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='reporter').user_set.add(reporter, other)
        Group.objects.create(name='warehouse_manager').user_set.add(manager)
        item = StockItem.objects.create(sku='BOX01', name='Boxes')
        location = Location.objects.create(code='A1')
        data = {'item': item.pk, 'location': location.pk, 'quantity': 0, 'description': 'Crushed'}
        self.client.force_login(reporter)
        self.assertContains(self.client.post(reverse('damagereport_create'), data), 'Quantity must be at least one.')
        self.assertFalse(DamageReport.objects.exists())
        data['quantity'] = 2
        self.assertEqual(self.client.post(reverse('damagereport_create'), data).status_code, 302)
        report = DamageReport.objects.get()
        action = lambda name, revision: self.client.post(reverse('damagereport_transition', kwargs={'pk': report.pk, 'action': name}), {'revision': revision})
        self.client.force_login(manager)
        action('review', 0)
        report.refresh_from_db(); self.assertEqual((report.status, report.appforge_revision), ('draft', 0))
        self.client.force_login(other)
        self.assertNotIn(report, list(self.client.get(reverse('damagereport_list')).context['object_list']))
        self.assertNotIn(report, list(self.client.get(reverse('damagereport_list'), {'q':'Crushed'}).context['object_list']))
        self.assertEqual(self.client.get(reverse('damagereport_detail', args=[report.pk])).status_code, 404)
        self.assertEqual(action('submit', 0).status_code, 404)
        self.client.force_login(reporter)
        action('submit', 0)
        report.refresh_from_db(); self.assertEqual((report.status, report.appforge_revision), ('submitted', 1))
        self.client.post(reverse('damagereport_update', args=[report.pk]), {**data, 'quantity':99})
        report.refresh_from_db(); self.assertEqual(report.quantity, 2)
        action('review', 1)
        report.refresh_from_db(); self.assertEqual((report.status, report.appforge_revision), ('submitted', 1))
        self.client.force_login(manager)
        action('review', 0)
        report.refresh_from_db(); self.assertEqual((report.status, report.appforge_revision), ('submitted', 1))
        action('review', 1)
        report.refresh_from_db(); self.assertEqual((report.status, report.appforge_revision), ('reviewed', 2))
