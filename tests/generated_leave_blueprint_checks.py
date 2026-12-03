"""Additional checks copied into a generated Leave Approvals project."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import LeaveRequest


class ShippedLeaveWorkflowTests(TestCase):
    def setUp(self):
        self.employee = User.objects.create_user('alice', password='test')
        self.other = User.objects.create_user('bob', password='test')
        self.manager = User.objects.create_user('manager', password='test')
        employees = Group.objects.create(name='employee')
        managers = Group.objects.create(name='manager')
        employees.user_set.add(self.employee, self.other)
        managers.user_set.add(self.manager)

    def action(self, obj, action, revision):
        return self.client.post(reverse('leaverequest_transition', kwargs={'pk':obj.pk, 'action':action}), {'revision':revision})

    def test_submission_approval_and_owner_boundaries(self):
        self.client.force_login(self.employee)
        create = reverse('leaverequest_create')
        invalid = self.client.post(create, {'start_date':'2026-02-03', 'end_date':'2026-02-01'})
        self.assertContains(invalid, 'End date must be on or after start date.')
        self.assertEqual(LeaveRequest.objects.count(), 0)
        self.assertEqual(self.client.post(create, {'start_date':'2026-02-01', 'end_date':'2026-02-03'}).status_code, 302)
        request = LeaveRequest.objects.get()
        self.assertEqual((request.status, request.appforge_owner_id), ('draft', self.employee.pk))
        self.action(request, 'submit', 0)
        request.refresh_from_db()
        self.assertEqual((request.status, request.appforge_revision), ('submitted', 1))
        self.action(request, 'approve', 1)
        request.refresh_from_db()
        self.assertEqual(request.status, 'submitted')
        self.client.force_login(self.other)
        for name in ('detail', 'update', 'delete'):
            self.assertEqual(self.client.get(reverse('leaverequest_'+name, args=[request.pk])).status_code, 404)
        self.assertEqual(self.action(request, 'submit', 1).status_code, 404)
        self.assertNotIn(request, list(self.client.get(reverse('leaverequest_list')).context['object_list']))
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse('leaverequest_detail', args=[request.pk])).status_code, 200)
        self.action(request, 'approve', 1)
        request.refresh_from_db()
        self.assertEqual(request.status, 'approved')

    def test_manager_with_employee_role_can_approve_own_request(self):
        Group.objects.get(name='employee').user_set.add(self.manager)
        self.client.force_login(self.manager)
        self.client.post(reverse('leaverequest_create'), {'start_date':'2026-03-01', 'end_date':'2026-03-02'})
        request = LeaveRequest.objects.get()
        self.action(request, 'submit', 0)
        self.action(request, 'approve', 1)
        request.refresh_from_db()
        self.assertEqual((request.appforge_owner_id, request.status), (self.manager.pk, 'approved'))
