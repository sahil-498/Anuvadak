"""Generated examination result validation and access checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Student, Exam, Result


class SchoolExaminationsTests(TestCase):
    def test_result_entry_limits_uniqueness_and_direct_edit_denial(self):
        grader = User.objects.create_user('grader', password='test')
        registrar = User.objects.create_user('registrar', password='test')
        Group.objects.create(name='exam_grader').user_set.add(grader)
        Group.objects.create(name='registrar').user_set.add(registrar)
        student = Student.objects.create(student_number='S-1', name='Sample student')
        exam = Exam.objects.create(title='Mathematics', format='written', held_on='2026-01-01')
        data = {'student': student.pk, 'exam': exam.pk, 'marks': 101, 'comment': 'Initial'}
        self.client.force_login(grader)
        self.assertContains(self.client.post(reverse('result_create'), data), 'Marks must be between zero and 100.')
        self.assertFalse(Result.objects.exists())
        data['marks'] = 75
        self.assertEqual(self.client.post(reverse('result_create'), data).status_code, 302)
        result = Result.objects.get()
        self.client.post(reverse('result_create'), data)
        self.assertEqual(Result.objects.count(), 1)
        denied = self.client.post(reverse('result_update', args=[result.pk]), {**data, 'marks': 90}, follow=True)
        self.assertContains(denied, "You don&#x27;t have permission to do that.", html=False)
        result.refresh_from_db(); self.assertEqual(result.marks, 75)
        self.client.force_login(registrar)
        self.assertEqual(self.client.post(reverse('result_update', args=[result.pk]), {**data, 'marks': 90}).status_code, 302)
        result.refresh_from_db(); self.assertEqual(result.marks, 90)
        outsider = User.objects.create_user('outsider', password='test')
        self.client.force_login(outsider)
        for url in (reverse('result_list'), reverse('result_detail', args=[result.pk])):
            response = self.client.get(url, follow=True)
            self.assertContains(response, "You don&#x27;t have permission to do that.", html=False)
            self.assertNotContains(response, 'Sample student')
