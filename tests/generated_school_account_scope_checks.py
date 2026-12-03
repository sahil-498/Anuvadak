"""Generated school student binding and read-only enrollment checks."""
from django.contrib.auth.models import Group, User
from django.test import Client, TestCase
from django.urls import reverse
from core.models import Student, Teacher, Course, Enrollment


class SchoolAccountScopeTests(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser('root', password='test', email='root@example.test')
        self.staff = User.objects.create_user('staff', password='test', is_staff=True)
        self.a = User.objects.create_user('a', password='test', is_staff=True)
        self.b = User.objects.create_user('b', password='test', is_staff=True)
        self.unlinked = User.objects.create_user('unlinked', password='test')
        Group.objects.get_or_create(name='admin')[0].user_set.add(self.staff)
        Group.objects.get_or_create(name='student')[0].user_set.add(self.a, self.b, self.unlinked)
        teacher = Teacher.objects.create(full_name='Example teacher', email='teacher@example.test', subject='Math')
        self.course = Course.objects.create(title='Mathematics', code='MATH', course_type='Core', teacher=teacher, credits=1)
        self.client.force_login(self.staff)
        for name in ('Alice', 'Bob'):
            response = self.client.post(reverse('student_create'), {'full_name': name, 'email': name.lower()+'@example.test',
                'grade_level': '1', 'appforge_account': self.a.pk})
            self.assertEqual(response.status_code, 302)
        self.students = [Student.objects.get(full_name='Alice'), Student.objects.get(full_name='Bob')]
        for student in self.students:
            self.assertIsNone(student.appforge_account_id)
            response = self.client.post(reverse('enrollment_create'), {'student': student.pk, 'course': self.course.pk,
                'enrollment_date': '2026-01-01', 'status': 'Enrolled'})
            self.assertEqual(response.status_code, 302)
        self.client.force_login(self.root)
        for student, user in zip(self.students, [self.a, self.b]):
            response = self.client.post(reverse('admin:core_student_change', args=[student.pk]),
                {'full_name': student.full_name, 'email': student.email, 'grade_level': '1',
                 'appforge_account': user.pk, '_save': 'Save'})
            self.assertEqual(response.status_code, 302)
            student.refresh_from_db(); self.assertEqual(student.appforge_account_id, user.pk)
        self.client = Client()

    def test_student_own_records_only_and_read_only(self):
        for user, own, other in [(self.a, self.students[0], self.students[1]), (self.b, self.students[1], self.students[0])]:
            self.client = Client(); self.client.force_login(user)
            for name, good, bad in [('student', own, other), ('enrollment', Enrollment.objects.get(student=own), Enrollment.objects.get(student=other))]:
                listing = self.client.get(reverse(name + '_list'))
                self.assertIn(good, list(listing.context['object_list']))
                self.assertNotIn(bad, list(listing.context['object_list']))
                self.assertNotIn(bad, list(self.client.get(reverse(name + '_list'), {'q': other.full_name}).context['object_list']))
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[good.pk])).status_code, 200)
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[bad.pk])).status_code, 404)
                self.assertRedirects(self.client.post(reverse(name + '_update', args=[good.pk]), {}), reverse('dashboard'))
            self.assertRedirects(self.client.post(reverse('enrollment_create'), {'student': other.pk, 'course': self.course.pk,
                'enrollment_date': '2026-01-01', 'status': 'Enrolled'}), reverse('dashboard'))
            self.assertEqual(Enrollment.objects.count(), 2)
            self.assertNotContains(self.client.get(reverse('course_detail', args=[self.course.pk])), other.full_name)
            self.client.post(reverse('admin:core_student_change', args=[other.pk]), {'appforge_account': user.pk})
            other.refresh_from_db(); self.assertNotEqual(other.appforge_account_id, user.pk)

    def test_unlinked_empty_staff_can_select_and_binding_is_unique(self):
        self.client.force_login(self.unlinked)
        for name in ('student', 'enrollment'):
            self.assertEqual(list(self.client.get(reverse(name + '_list')).context['object_list']), [])
        self.assertEqual(self.client.get(reverse('student_detail', args=[self.students[0].pk])).status_code, 404)
        self.client.force_login(self.staff)
        choices = self.client.get(reverse('enrollment_create')).context['form'].fields['student'].queryset
        self.assertEqual(set(choices), set(self.students))
        self.client.post(reverse('student_update', args=[self.students[0].pk]), {'full_name': 'Alice',
            'email': 'alice@example.test', 'grade_level': '1', 'appforge_account': self.b.pk})
        self.students[0].refresh_from_db(); self.assertEqual(self.students[0].appforge_account_id, self.a.pk)
        self.client.force_login(self.root)
        response = self.client.post(reverse('admin:core_student_change', args=[self.students[1].pk]),
            {'full_name': 'Bob', 'email': 'bob@example.test', 'grade_level': '1', 'appforge_account': self.a.pk, '_save': 'Save'})
        self.assertEqual(response.status_code, 200)
        self.students[1].refresh_from_db(); self.assertEqual(self.students[1].appforge_account_id, self.b.pk)
