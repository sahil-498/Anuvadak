"""Generated general Gym member binding and enrollment checks."""
from django.contrib.auth.models import Group, User
from django.test import Client, TestCase
from django.urls import reverse
from core.models import Member, ClassSession, Enrollment


class GymAccountScopeTests(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser('root', password='test', email='root@example.test')
        self.staff = User.objects.create_user('staff', password='test', is_staff=True)
        self.a = User.objects.create_user('a', password='test', is_staff=True)
        self.b = User.objects.create_user('b', password='test', is_staff=True)
        self.unlinked = User.objects.create_user('unlinked', password='test')
        Group.objects.get_or_create(name='trainer')[0].user_set.add(self.staff)
        Group.objects.get_or_create(name='member')[0].user_set.add(self.a, self.b, self.unlinked)
        self.session = ClassSession.objects.create(title='Example class')
        self.client.force_login(self.staff)
        for name in ('Alice', 'Bob'):
            self.assertEqual(self.client.post(reverse('member_create'), {'first_name': name,
                'appforge_account': self.a.pk}).status_code, 302)
        self.members = [Member.objects.get(first_name='Alice'), Member.objects.get(first_name='Bob')]
        for member in self.members:
            self.assertIsNone(member.appforge_account_id)
            response = self.client.post(reverse('enrollment_create'), {'member': member.pk,
                'class_session': self.session.pk, 'status': 'booked'})
            self.assertEqual(response.status_code, 302)
        self.client.force_login(self.root)
        for member, user in zip(self.members, [self.a, self.b]):
            response = self.client.post(reverse('admin:core_member_change', args=[member.pk]),
                {'first_name': member.first_name, 'appforge_account': user.pk, '_save': 'Save'})
            self.assertEqual(response.status_code, 302)
            member.refresh_from_db(); self.assertEqual(member.appforge_account_id, user.pk)
        self.client = Client()

    def test_member_own_records_only_and_read_only(self):
        for user, own, other in [(self.a, self.members[0], self.members[1]), (self.b, self.members[1], self.members[0])]:
            self.client = Client(); self.client.force_login(user)
            for name, good, bad in [('member', own, other), ('enrollment', Enrollment.objects.get(member=own), Enrollment.objects.get(member=other))]:
                listing = self.client.get(reverse(name + '_list'))
                self.assertIn(good, list(listing.context['object_list']))
                self.assertNotIn(bad, list(listing.context['object_list']))
                self.assertNotIn(bad, list(self.client.get(reverse(name + '_list'), {'q': other.first_name}).context['object_list']))
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[good.pk])).status_code, 200)
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[bad.pk])).status_code, 404)
                self.assertRedirects(self.client.post(reverse(name + '_update', args=[good.pk]), {}), reverse('dashboard'))
            self.assertNotContains(self.client.get(reverse('classsession_detail', args=[self.session.pk])), other.first_name)
            self.client.post(reverse('admin:core_member_change', args=[other.pk]), {'appforge_account': user.pk})
            other.refresh_from_db(); self.assertNotEqual(other.appforge_account_id, user.pk)

    def test_unlinked_empty_staff_can_select_and_binding_is_unique(self):
        self.client.force_login(self.unlinked)
        for name in ('member', 'enrollment'):
            self.assertEqual(list(self.client.get(reverse(name + '_list')).context['object_list']), [])
        self.assertEqual(self.client.get(reverse('member_detail', args=[self.members[0].pk])).status_code, 404)
        self.client.force_login(self.staff)
        choices = self.client.get(reverse('enrollment_create')).context['form'].fields['member'].queryset
        self.assertEqual(set(choices), set(self.members))
        self.client.post(reverse('member_update', args=[self.members[0].pk]), {'first_name': 'Alice', 'appforge_account': self.b.pk})
        self.members[0].refresh_from_db(); self.assertEqual(self.members[0].appforge_account_id, self.a.pk)
        self.client.force_login(self.root)
        other = self.members[1]
        response = self.client.post(reverse('admin:core_member_change', args=[other.pk]),
            {'first_name': other.first_name, 'appforge_account': self.a.pk, '_save': 'Save'})
        self.assertEqual(response.status_code, 200)
        other.refresh_from_db(); self.assertEqual(other.appforge_account_id, self.b.pk)
