"""Generated reading-program records and staff permission checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import ReadingProgram, Participant, Participation


class LibraryReadingProgramTests(TestCase):
    def test_participation_validation_uniqueness_and_permission_denial(self):
        coordinator = User.objects.create_user('coordinator', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='program_coordinator').user_set.add(coordinator)
        Group.objects.create(name='library_manager').user_set.add(manager)
        self.client.force_login(manager)
        dates = {'title': 'Summer reading', 'starts_on': '2026-06-02', 'ends_on': '2026-06-01'}
        self.assertContains(self.client.post(reverse('readingprogram_create'), dates), 'Program end must not precede its start.')
        self.assertFalse(ReadingProgram.objects.exists())
        dates['ends_on'] = '2026-08-01'
        self.assertEqual(self.client.post(reverse('readingprogram_create'), dates).status_code, 302)
        program = ReadingProgram.objects.get()
        participant = Participant.objects.create(name='Sample participant', reference='P-1')
        data = {'program': program.pk, 'participant': participant.pk, 'books_read': -1, 'status': 'enrolled'}
        self.client.force_login(coordinator)
        self.assertContains(self.client.post(reverse('participation_create'), data), 'Books read cannot be negative.')
        self.assertFalse(Participation.objects.exists())
        data['books_read'] = 3
        self.assertEqual(self.client.post(reverse('participation_create'), data).status_code, 302)
        item = Participation.objects.get()
        self.client.post(reverse('participation_create'), data)
        self.assertEqual(Participation.objects.count(), 1)
        denied = self.client.post(reverse('participation_update', args=[item.pk]), {**data, 'books_read': 5}, follow=True)
        self.assertContains(denied, "You don&#x27;t have permission to do that.", html=False)
        item.refresh_from_db(); self.assertEqual(item.books_read, 3)
        self.client.force_login(manager)
        self.assertEqual(self.client.post(reverse('participation_update', args=[item.pk]), {**data, 'books_read': 5}).status_code, 302)
        item.refresh_from_db(); self.assertEqual(item.books_read, 5)
        outsider = User.objects.create_user('outsider', password='test'); self.client.force_login(outsider)
        for url in (reverse('participant_list'), reverse('participation_detail', args=[item.pk])):
            self.assertContains(self.client.get(url, follow=True), "You don&#x27;t have permission to do that.", html=False)
