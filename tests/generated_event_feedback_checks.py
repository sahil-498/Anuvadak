"""Generated event feedback record and staff permission checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Event, Attendee, Feedback


class EventFeedbackTests(TestCase):
    def test_record_feedback_validation_uniqueness_and_direct_denial(self):
        clerk = User.objects.create_user('clerk', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='feedback_clerk').user_set.add(clerk)
        Group.objects.create(name='event_manager').user_set.add(manager)
        event = Event.objects.create(name='Example event', held_on='2026-01-01')
        attendee = Attendee.objects.create(event=event, name='Sample attendee', email='sample@example.test')
        data = {'attendee': attendee.pk, 'rating': 6, 'comment': 'Useful', 'status': 'recorded'}
        self.client.force_login(clerk)
        self.assertContains(self.client.post(reverse('feedback_create'), data), 'Rating must be between 1 and 5.')
        self.assertFalse(Feedback.objects.exists())
        data['rating'] = 4
        self.assertEqual(self.client.post(reverse('feedback_create'), data).status_code, 302)
        item = Feedback.objects.get()
        self.client.post(reverse('feedback_create'), data)
        self.assertEqual(Feedback.objects.count(), 1)
        denied = self.client.post(reverse('feedback_update', args=[item.pk]), {**data, 'rating': 5}, follow=True)
        self.assertContains(denied, "You don&#x27;t have permission to do that.", html=False)
        item.refresh_from_db(); self.assertEqual(item.rating, 4)
        self.client.force_login(manager)
        self.assertEqual(self.client.post(reverse('feedback_update', args=[item.pk]), {**data, 'status': 'reviewed'}).status_code, 302)
        item.refresh_from_db(); self.assertEqual(item.status, 'reviewed')
        outsider = User.objects.create_user('outsider', password='test'); self.client.force_login(outsider)
        for url in (reverse('attendee_list'), reverse('feedback_detail', args=[item.pk])):
            self.assertContains(self.client.get(url, follow=True), "You don&#x27;t have permission to do that.", html=False)
