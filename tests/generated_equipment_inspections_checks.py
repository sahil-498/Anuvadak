"""Generated inspection workflow and private inspector access checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Equipment, InspectionType, Inspection


class EquipmentInspectionTests(TestCase):
    def test_inspection_review_and_inspector_isolation(self):
        first = User.objects.create_user('inspector_a', password='test')
        second = User.objects.create_user('inspector_b', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='inspector').user_set.add(first, second)
        Group.objects.create(name='inspection_manager').user_set.add(manager)
        equipment = Equipment.objects.create(asset_number='ASSET-1', name='Pump')
        kind = InspectionType.objects.create(name='Visual')
        data = {'equipment': equipment.pk, 'inspection_type': kind.pk,
                'inspected_on': '2026-01-01', 'result': 'fail', 'findings': 'Damaged guard'}
        self.client.force_login(first)
        self.assertEqual(self.client.post(reverse('inspection_create'), data).status_code, 302)
        report = Inspection.objects.get()
        def transition(action, revision):
            return self.client.post(reverse('inspection_transition', kwargs={'pk': report.pk, 'action': action}), {'revision': revision})
        self.client.force_login(manager)
        transition('review', 0)
        report.refresh_from_db(); self.assertEqual((report.status, report.appforge_revision), ('draft', 0))
        self.client.force_login(second)
        self.assertNotIn(report, list(self.client.get(reverse('inspection_list')).context['object_list']))
        self.assertNotIn(report, list(self.client.get(reverse('inspection_list'), {'q': 'Damaged guard'}).context['object_list']))
        self.assertEqual(self.client.get(reverse('inspection_detail', args=[report.pk])).status_code, 404)
        self.assertEqual(transition('submit', 0).status_code, 404)
        self.client.force_login(first)
        transition('submit', 0)
        report.refresh_from_db(); self.assertEqual((report.status, report.appforge_revision), ('submitted', 1))
        self.client.post(reverse('inspection_update', args=[report.pk]), {**data, 'result': 'pass'})
        report.refresh_from_db(); self.assertEqual(report.result, 'fail')
        transition('review', 1)
        report.refresh_from_db(); self.assertEqual((report.status, report.appforge_revision), ('submitted', 1))
        self.client.force_login(manager)
        transition('review', 0)
        report.refresh_from_db(); self.assertEqual((report.status, report.appforge_revision), ('submitted', 1))
        transition('review', 1)
        report.refresh_from_db(); self.assertEqual((report.status, report.appforge_revision), ('reviewed', 2))
