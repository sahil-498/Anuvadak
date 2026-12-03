"""Run in the generated staff training application."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Employee, Course, Completion


class TrainingCompletionTests(TestCase):
    def test_completion_uniqueness_and_read_only_auditor(self):
        coordinator = User.objects.create_user('coordinator', password='test')
        auditor = User.objects.create_user('auditor', password='test')
        Group.objects.create(name='training_coordinator').user_set.add(coordinator)
        Group.objects.create(name='compliance_auditor').user_set.add(auditor)
        employee = Employee.objects.create(employee_number='E1', full_name='Sample Employee')
        course = Course.objects.create(title='Safety', category='safety')
        data = {'employee': employee.pk, 'course': course.pk, 'completed_on': '2026-01-01'}
        self.client.force_login(coordinator)
        self.assertEqual(self.client.post(reverse('completion_create'), data).status_code, 302)
        item = Completion.objects.get()
        duplicate = self.client.post(reverse('completion_create'), data)
        self.assertEqual(duplicate.status_code, 200)
        self.assertTrue(duplicate.context['form'].errors)
        self.assertEqual(Completion.objects.count(), 1)
        self.client.force_login(auditor)
        self.assertEqual(self.client.get(reverse('completion_detail', args=[item.pk])).status_code, 200)
        self.client.post(reverse('completion_update', args=[item.pk]), {**data, 'completed_on': '2026-02-01'})
        item.refresh_from_db()
        self.assertEqual(str(item.completed_on), '2026-01-01')
