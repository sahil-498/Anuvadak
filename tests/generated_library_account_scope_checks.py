"""Generated library account binding and member isolation checks."""
from django.contrib.auth.models import Group, User
from django.test import Client, TestCase
from django.urls import reverse
from core.models import Author, Book, Member, Loan


class LibraryAccountScopeTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('root', password='test', email='root@example.test')
        self.staff = User.objects.create_user('librarian', password='test')
        self.a = User.objects.create_user('a', password='test', is_staff=True)
        self.b = User.objects.create_user('b', password='test', is_staff=True)
        self.unlinked = User.objects.create_user('unlinked', password='test')
        Group.objects.get_or_create(name='librarian')[0].user_set.add(self.staff)
        Group.objects.get_or_create(name='member')[0].user_set.add(self.a, self.b, self.unlinked)
        author = Author.objects.create(full_name='Example author')
        self.book = Book.objects.create(title='Example title', isbn='ISBN-1', author=author)
        self.members = [Member.objects.create(full_name='Alice Private', email='alice@example.test', membership_type='Standard'),
                        Member.objects.create(full_name='Bob Private', email='bob@example.test', membership_type='Standard')]
        self.client.force_login(self.staff)
        for member in self.members:
            response = self.client.post(reverse('loan_create'), {'book': self.book.pk, 'borrower': member.pk,
                'loaned_on': '2026-01-01', 'due_on': '2026-01-15', 'returned': False})
            self.assertEqual(response.status_code, 302)
        self.client.force_login(self.admin)
        for member, user in zip(self.members, [self.a, self.b]):
            response = self.client.post(reverse('admin:core_member_change', args=[member.pk]),
                {'full_name': member.full_name, 'email': member.email, 'membership_type': 'Standard',
                 'appforge_account': user.pk, '_save': 'Save'})
            self.assertEqual(response.status_code, 302)
            member.refresh_from_db(); self.assertEqual(member.appforge_account_id, user.pk)
        self.client = Client()

    def test_member_own_records_only_and_read_only(self):
        for user, own, other in [(self.a, self.members[0], self.members[1]), (self.b, self.members[1], self.members[0])]:
            self.client = Client(); self.client.force_login(user)
            for name, good, bad in [('member', own, other), ('loan', Loan.objects.get(borrower=own), Loan.objects.get(borrower=other))]:
                listing = self.client.get(reverse(name + '_list'))
                self.assertIn(good, list(listing.context['object_list']))
                self.assertNotIn(bad, list(listing.context['object_list']))
                self.assertNotIn(bad, list(self.client.get(reverse(name + '_list'), {'q': other.full_name.split()[0]}).context['object_list']))
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[good.pk])).status_code, 200)
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[bad.pk])).status_code, 404)
                self.assertRedirects(self.client.post(reverse(name + '_update', args=[good.pk]), {}), reverse('dashboard'))
            detail = self.client.get(reverse('book_detail', args=[self.book.pk]))
            self.assertNotContains(detail, other.full_name)
            self.client.post(reverse('admin:core_member_change', args=[other.pk]), {'appforge_account': user.pk})
            other.refresh_from_db(); self.assertNotEqual(other.appforge_account_id, user.pk)

    def test_unlinked_member_is_empty_and_staff_can_see_all(self):
        self.client.force_login(self.unlinked)
        for name in ('member', 'loan'):
            self.assertEqual(list(self.client.get(reverse(name + '_list')).context['object_list']), [])
        self.assertEqual(self.client.get(reverse('member_detail', args=[self.members[0].pk])).status_code, 404)
        self.client.force_login(self.staff)
        self.assertEqual(set(self.client.get(reverse('member_list')).context['object_list']), set(self.members))
        choices = self.client.get(reverse('loan_create')).context['form'].fields['borrower'].queryset
        self.assertEqual(set(choices), set(self.members))

    def test_binding_uniqueness_and_non_admin_cannot_change_binding(self):
        own, other = self.members
        self.client.force_login(self.staff)
        self.client.post(reverse('member_update', args=[own.pk]), {'full_name': own.full_name, 'email': own.email,
            'membership_type': 'Standard', 'appforge_account': self.b.pk})
        own.refresh_from_db(); self.assertEqual(own.appforge_account_id, self.a.pk)
        self.client.force_login(self.admin)
        response = self.client.post(reverse('admin:core_member_change', args=[other.pk]),
            {'full_name': other.full_name, 'email': other.email, 'membership_type': 'Standard',
             'appforge_account': self.a.pk, '_save': 'Save'})
        self.assertEqual(response.status_code, 200)
        other.refresh_from_db(); self.assertEqual(other.appforge_account_id, self.b.pk)
