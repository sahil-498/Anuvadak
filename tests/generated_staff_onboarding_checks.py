"""Generated staff onboarding task and role checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Employee, ChecklistItem, OnboardingTask


class StaffOnboardingTests(TestCase):
    def test_task_completion_duplicate_and_direct_delete_denial(self):
        coordinator = User.objects.create_user('coordinator', password='test')
        Group.objects.create(name='onboarding_coordinator').user_set.add(coordinator)
        employee = Employee.objects.create(name='Sample employee', staff_reference='EMP-1', start_date='2026-01-01')
        item = ChecklistItem.objects.create(title='Orientation')
        data = {'employee': employee.pk, 'item': item.pk, 'due_on': '2026-01-05', 'notes': 'First day'}
        self.client.force_login(coordinator)
        self.assertEqual(self.client.post(reverse('onboardingtask_create'), data).status_code, 302)
        task = OnboardingTask.objects.get()
        self.client.post(reverse('onboardingtask_create'), data)
        self.assertEqual(OnboardingTask.objects.count(), 1)
        denied = self.client.post(reverse('onboardingtask_delete', args=[task.pk]), follow=True)
        self.assertContains(denied, "You don&#x27;t have permission to do that.", html=False)
        self.assertTrue(OnboardingTask.objects.filter(pk=task.pk).exists())
        url = reverse('onboardingtask_transition', kwargs={'pk': task.pk, 'action': 'complete'})
        self.client.post(url, {'revision': 0})
        task.refresh_from_db(); self.assertEqual((task.status, task.appforge_revision), ('completed', 1))
        self.client.post(url, {'revision': 1})
        task.refresh_from_db(); self.assertEqual((task.status, task.appforge_revision), ('completed', 1))
        self.client.post(reverse('onboardingtask_update', args=[task.pk]), {**data, 'notes': 'Changed'})
        task.refresh_from_db(); self.assertEqual(task.notes, 'First day')
        outsider = User.objects.create_user('outsider', password='test')
        self.client.force_login(outsider)
        for url in (reverse('onboardingtask_list'), reverse('onboardingtask_detail', args=[task.pk])):
            response = self.client.get(url, follow=True)
            self.assertContains(response, "You don&#x27;t have permission to do that.", html=False)
            self.assertNotContains(response, 'Sample employee')
