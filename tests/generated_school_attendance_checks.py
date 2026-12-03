"""Run against the generated school attendance project."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Student, ClassSession, Attendance


class AttendanceTests(TestCase):
    def test_attendance_unique_and_auditor_cannot_edit(self):
        teacher = User.objects.create_user('teacher', password='test')
        auditor = User.objects.create_user('auditor', password='test')
        Group.objects.create(name='teacher').user_set.add(teacher)
        Group.objects.create(name='attendance_auditor').user_set.add(auditor)
        student = Student.objects.create(student_number='S1', full_name='Student One')
        session = ClassSession.objects.create(class_name='Science', session_date='2026-03-01')
        payload = {'student': student.pk, 'session': session.pk, 'status': 'present'}
        self.client.force_login(teacher)
        self.assertEqual(self.client.post(reverse('attendance_create'), payload).status_code, 302)
        record = Attendance.objects.get()
        duplicate = self.client.post(reverse('attendance_create'), payload)
        self.assertEqual(duplicate.status_code, 200)
        self.assertTrue(duplicate.context['form'].errors)
        self.assertEqual(Attendance.objects.count(), 1)
        self.client.force_login(auditor)
        self.assertEqual(self.client.get(reverse('attendance_detail', args=[record.pk])).status_code, 200)
        self.client.post(reverse('attendance_update', args=[record.pk]), {**payload, 'status': 'absent'})
        record.refresh_from_db()
        self.assertEqual(record.status, 'present')
