"""Run inside the generated supplier qualification application."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Supplier, ReviewCriterion, Assessment


class SupplierQualificationTests(TestCase):
    def test_assessment_review_and_assessor_isolation(self):
        assessor = User.objects.create_user('assessor_a', password='test')
        other = User.objects.create_user('assessor_b', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='assessor').user_set.add(assessor, other)
        Group.objects.create(name='qualification_manager').user_set.add(manager)
        supplier = Supplier.objects.create(name='Sample supplier', reference='SUP-01')
        criterion = ReviewCriterion.objects.create(name='Documentation')
        data = {'supplier': supplier.pk, 'criterion': criterion.pk, 'assessed_on': '2026-01-01',
                'scope': 'Safety', 'findings': 'Documents reviewed'}
        self.client.force_login(assessor)
        self.assertEqual(self.client.post(reverse('assessment_create'), data).status_code, 302)
        item = Assessment.objects.get()
        def transition(action, revision):
            return self.client.post(reverse('assessment_transition', kwargs={'pk': item.pk, 'action': action}), {'revision': revision})
        transition('approve', 0)
        item.refresh_from_db(); self.assertEqual((item.status, item.appforge_revision), ('draft', 0))
        self.client.force_login(manager)
        transition('approve', 0)
        item.refresh_from_db(); self.assertEqual((item.status, item.appforge_revision), ('draft', 0))
        self.client.force_login(other)
        self.assertNotIn(item, list(self.client.get(reverse('assessment_list')).context['object_list']))
        self.assertNotIn(item, list(self.client.get(reverse('assessment_list'), {'q': 'Safety'}).context['object_list']))
        self.assertEqual(self.client.get(reverse('assessment_detail', args=[item.pk])).status_code, 404)
        self.assertEqual(transition('submit', 0).status_code, 404)
        self.client.force_login(assessor)
        transition('submit', 0)
        item.refresh_from_db(); self.assertEqual((item.status, item.appforge_revision), ('submitted', 1))
        self.client.post(reverse('assessment_update', args=[item.pk]), {**data, 'scope': 'Altered'})
        item.refresh_from_db(); self.assertEqual(item.scope, 'Safety')
        self.client.force_login(manager)
        transition('approve', 0)
        item.refresh_from_db(); self.assertEqual((item.status, item.appforge_revision), ('submitted', 1))
        transition('approve', 1)
        item.refresh_from_db(); self.assertEqual((item.status, item.appforge_revision), ('approved', 2))
        transition('reject', 2)
        item.refresh_from_db(); self.assertEqual((item.status, item.appforge_revision), ('approved', 2))
