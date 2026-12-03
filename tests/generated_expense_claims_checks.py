from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import ExpenseClaim

class ExpenseWorkflowTests(TestCase):
    def setUp(self):
        self.employee = User.objects.create_user('employee', password='test')
        self.other = User.objects.create_user('other', password='test')
        self.manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='employee').user_set.add(self.employee, self.other)
        Group.objects.create(name='manager').user_set.add(self.manager)

    def action(self, claim, name, revision):
        return self.client.post(reverse('expenseclaim_transition', kwargs={'pk':claim.pk,'action':name}), {'revision':revision})

    def test_submit_approve_and_ownership(self):
        self.client.force_login(self.employee)
        form = {'description':'Travel', 'amount':'0.00', 'incurred_on':'2026-11-05'}
        response = self.client.post(reverse('expenseclaim_create'), form)
        self.assertContains(response, 'Amount must be positive.')
        self.assertFalse(ExpenseClaim.objects.exists())
        form['amount'] = '12.50'
        self.assertEqual(self.client.post(reverse('expenseclaim_create'), form).status_code, 302)
        claim = ExpenseClaim.objects.get()
        self.assertEqual((claim.status, claim.appforge_owner_id), ('draft', self.employee.pk))
        self.action(claim, 'submit', 0)
        claim.refresh_from_db()
        self.assertEqual(claim.status, 'submitted')
        self.action(claim, 'approve', 1)
        claim.refresh_from_db()
        self.assertEqual(claim.status, 'submitted')
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('expenseclaim_detail',args=[claim.pk])).status_code, 404)
        self.assertEqual(self.action(claim, 'approve', 1).status_code, 404)
        self.client.force_login(self.manager)
        self.action(claim, 'approve', 1)
        claim.refresh_from_db()
        self.assertEqual(claim.status, 'approved')
