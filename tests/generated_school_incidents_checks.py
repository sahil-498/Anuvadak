"""Generated school incident review and reporter isolation checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Student, Classroom, Incident


class SchoolIncidentTests(TestCase):
    def test_incident_review_and_reporter_isolation(self):
        first = User.objects.create_user('reporter_a', password='test')
        second = User.objects.create_user('reporter_b', password='test')
        administrator = User.objects.create_user('administrator', password='test')
        Group.objects.create(name='incident_reporter').user_set.add(first, second)
        Group.objects.create(name='school_administrator').user_set.add(administrator)
        student = Student.objects.create(name='Sample student', student_number='ST-1')
        classroom = Classroom.objects.create(name='Room 1')
        data = {'student': student.pk, 'classroom': classroom.pk, 'occurred_on': '2026-01-01',
                'category': 'safety', 'details': 'Sample incident'}
        self.client.force_login(first)
        self.assertEqual(self.client.post(reverse('incident_create'), data).status_code, 302)
        incident = Incident.objects.get()
        def transition(action, revision):
            return self.client.post(reverse('incident_transition', kwargs={'pk': incident.pk, 'action': action}), {'revision': revision})
        self.client.force_login(administrator)
        transition('review', 0)
        incident.refresh_from_db(); self.assertEqual((incident.status, incident.appforge_revision), ('draft', 0))
        self.client.force_login(second)
        self.assertNotIn(incident, list(self.client.get(reverse('incident_list')).context['object_list']))
        self.assertNotIn(incident, list(self.client.get(reverse('incident_list'), {'q': 'Sample incident'}).context['object_list']))
        self.assertEqual(self.client.get(reverse('incident_detail', args=[incident.pk])).status_code, 404)
        self.assertEqual(transition('submit', 0).status_code, 404)
        self.client.force_login(first)
        transition('submit', 0)
        incident.refresh_from_db(); self.assertEqual((incident.status, incident.appforge_revision), ('submitted', 1))
        self.client.post(reverse('incident_update', args=[incident.pk]), {**data, 'details': 'Changed'})
        incident.refresh_from_db(); self.assertEqual(incident.details, 'Sample incident')
        transition('review', 1)
        incident.refresh_from_db(); self.assertEqual((incident.status, incident.appforge_revision), ('submitted', 1))
        self.client.force_login(administrator)
        transition('review', 0)
        incident.refresh_from_db(); self.assertEqual((incident.status, incident.appforge_revision), ('submitted', 1))
        transition('review', 1)
        incident.refresh_from_db(); self.assertEqual((incident.status, incident.appforge_revision), ('reviewed', 2))
