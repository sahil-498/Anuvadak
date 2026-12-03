"""Generated HR employee-binding and read-scope checks."""
from django.contrib.auth.models import Group, User
from django.test import Client, TestCase
from django.urls import reverse
from core.models import Employee, Attendance, Department


class HrAccountScopeTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('root', password='test', email='root@example.test')
        self.staff = User.objects.create_user('hr', password='test', is_staff=True)
        self.a = User.objects.create_user('a', password='test', is_staff=True)
        self.b = User.objects.create_user('b', password='test', is_staff=True)
        self.unlinked = User.objects.create_user('unlinked', password='test')
        Group.objects.get_or_create(name='hr_admin')[0].user_set.add(self.staff)
        Group.objects.get_or_create(name='employee')[0].user_set.add(self.a, self.b, self.unlinked)
        self.client.force_login(self.staff)
        for name in ('Alice', 'Bob'):
            self.assertEqual(self.client.post(reverse('employee_create'), {'first_name': name, 'last_name': 'Private',
                'appforge_account': self.a.pk}).status_code, 302)
        self.employees = [Employee.objects.get(first_name='Alice'), Employee.objects.get(first_name='Bob')]
        self.department = Department.objects.create(name='Example department', manager=self.employees[1])
        for employee in self.employees:
            self.assertIsNone(employee.appforge_account_id)
            self.assertEqual(self.client.post(reverse('attendance_create'), {'employee': employee.pk,
                'date': '2026-01-01', 'status': 'present'}).status_code, 302)
        self.client.force_login(self.admin)
        for employee, user in zip(self.employees, [self.a, self.b]):
            response = self.client.post(reverse('admin:core_employee_change', args=[employee.pk]),
                {'first_name': employee.first_name, 'last_name': 'Private', 'appforge_account': user.pk, '_save': 'Save'})
            self.assertEqual(response.status_code, 302)
            employee.refresh_from_db(); self.assertEqual(employee.appforge_account_id, user.pk)
        self.client = Client()

    def test_employee_own_records_only_and_read_only(self):
        for user, own, other in [(self.a, self.employees[0], self.employees[1]), (self.b, self.employees[1], self.employees[0])]:
            self.client = Client(); self.client.force_login(user)
            for name, good, bad in [('employee', own, other), ('attendance', Attendance.objects.get(employee=own), Attendance.objects.get(employee=other))]:
                listing = self.client.get(reverse(name + '_list'))
                self.assertIn(good, list(listing.context['object_list']))
                self.assertNotIn(bad, list(listing.context['object_list']))
                self.assertNotIn(bad, list(self.client.get(reverse(name + '_list'), {'q': other.first_name}).context['object_list']))
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[good.pk])).status_code, 200)
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[bad.pk])).status_code, 404)
                self.assertRedirects(self.client.post(reverse(name + '_update', args=[good.pk]), {}), reverse('dashboard'))
            self.client.post(reverse('admin:core_employee_change', args=[other.pk]), {'appforge_account': user.pk})
            other.refresh_from_db(); self.assertNotEqual(other.appforge_account_id, user.pk)
        self.client.force_login(self.a)
        self.assertNotContains(self.client.get(reverse('department_detail', args=[self.department.pk])), 'Bob')

    def test_unlinked_user_empty_and_staff_can_select_all(self):
        self.client.force_login(self.unlinked)
        for name in ('employee', 'attendance'):
            self.assertEqual(list(self.client.get(reverse(name + '_list')).context['object_list']), [])
        self.assertEqual(self.client.get(reverse('employee_detail', args=[self.employees[0].pk])).status_code, 404)
        self.client.force_login(self.staff)
        self.assertEqual(set(self.client.get(reverse('employee_list')).context['object_list']), set(self.employees))
        choices = self.client.get(reverse('attendance_create')).context['form'].fields['employee'].queryset
        self.assertEqual(set(choices), set(self.employees))
        manager = User.objects.create_user('manager', password='test')
        Group.objects.get_or_create(name='manager')[0].user_set.add(manager)
        self.client.force_login(manager)
        self.assertEqual(set(self.client.get(reverse('employee_list')).context['object_list']), set(self.employees))

    def test_binding_uniqueness_and_non_admin_cannot_change_binding(self):
        own, other = self.employees
        self.client.force_login(self.staff)
        self.client.post(reverse('employee_update', args=[own.pk]), {'first_name': own.first_name, 'last_name': 'Private',
            'appforge_account': self.b.pk})
        own.refresh_from_db(); self.assertEqual(own.appforge_account_id, self.a.pk)
        self.client.force_login(self.admin)
        response = self.client.post(reverse('admin:core_employee_change', args=[other.pk]),
            {'first_name': other.first_name, 'last_name': 'Private', 'appforge_account': self.a.pk, '_save': 'Save'})
        self.assertEqual(response.status_code, 200)
        other.refresh_from_db(); self.assertEqual(other.appforge_account_id, self.b.pk)
