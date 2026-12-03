from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Equipment, MaintenanceCategory, WorkOrder, AppforgeTransitionAudit


class MaintenanceWorkflowTests(TestCase):
    def setUp(self):
        self.manager = User.objects.create_user('manager', password='test')
        self.tech = User.objects.create_user('tech', password='test')
        self.viewer = User.objects.create_user('viewer', password='test')
        for name, user in [('manager', self.manager), ('technician', self.tech), ('viewer', self.viewer)]:
            Group.objects.create(name=name).user_set.add(user)
        self.equipment = Equipment.objects.create(asset_tag='A1', name='Pump', location='Plant')
        self.category = MaintenanceCategory.objects.create(name='Repair')

    def action(self, order, action, revision):
        return self.client.post(reverse('workorder_transition', kwargs={'pk': order.pk, 'action': action}), {'revision': revision})

    def test_main_workflow_and_permissions(self):
        self.client.force_login(self.manager)
        response = self.client.post(reverse('workorder_create'), {'reference':'WO1', 'equipment':self.equipment.pk,
            'category':self.category.pk, 'description':'Pump leaks', 'requested_on':'2026-11-06', 'status':'Completed'})
        self.assertEqual(response.status_code, 302)
        order = WorkOrder.objects.get()
        self.assertEqual(order.status, 'Open')
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse('workorder_list')).status_code, 200)
        self.assertRedirects(self.client.post(reverse('workorder_create'), {}), reverse('dashboard'))
        self.action(order, 'start', 0)
        order.refresh_from_db()
        self.assertEqual(order.status, 'Open')
        self.client.force_login(self.tech)
        self.assertRedirects(self.client.post(reverse('workorder_create'), {}), reverse('dashboard'))
        self.action(order, 'complete', 0)
        order.refresh_from_db()
        self.assertEqual(order.status, 'Open')
        self.action(order, 'start', 0)
        order.refresh_from_db()
        self.assertEqual((order.status, order.appforge_revision), ('In Progress', 1))
        self.action(order, 'complete', 0)
        order.refresh_from_db()
        self.assertEqual(order.status, 'In Progress')
        self.action(order, 'complete', 1)
        order.refresh_from_db()
        self.assertEqual(order.status, 'Completed')
        self.assertEqual(AppforgeTransitionAudit.objects.filter(object_pk=order.pk).count(), 2)
        self.assertRedirects(self.client.post(reverse('workorder_delete', args=[order.pk])), reverse('dashboard'))
        self.assertTrue(WorkOrder.objects.filter(pk=order.pk).exists())
