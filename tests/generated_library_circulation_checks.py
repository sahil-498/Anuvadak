from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Book, Member, Loan, CirculationEvent

class LibraryCirculationWorkflowTests(TestCase):
    def setUp(self):
        self.librarian=User.objects.create_user('librarian',password='test')
        self.assistant=User.objects.create_user('assistant',password='test')
        Group.objects.create(name='librarian').user_set.add(self.librarian)
        Group.objects.create(name='assistant').user_set.add(self.assistant)
        self.book=Book.objects.create(title='Example',available=1)
        self.member=Member.objects.create(full_name='Reader')
        self.client.force_login(self.librarian)

    def action(self,loan,name,revision):
        return self.client.post(reverse('loan_transition',kwargs={'pk':loan.pk,'action':name}),{'revision':revision})

    def test_issue_return_and_permission_denial(self):
        response=self.client.post(reverse('loan_create'),{'book':self.book.pk,'member':self.member.pk})
        self.assertEqual(response.status_code,302)
        loan=Loan.objects.get()
        self.assertEqual((loan.member_id,loan.status),(self.member.pk,'draft'))
        self.client.force_login(self.assistant)
        self.action(loan,'issue',0)
        self.book.refresh_from_db(); loan.refresh_from_db()
        self.assertEqual((loan.status,self.book.available),('draft',1))
        self.client.force_login(self.librarian)
        self.action(loan,'issue',0)
        self.book.refresh_from_db(); loan.refresh_from_db()
        self.assertEqual((loan.status,self.book.available),('issued',0))
        self.assertEqual(CirculationEvent.objects.filter(loan=loan,action='issued').count(),1)
        another=Loan.objects.create(book=self.book,member=self.member)
        self.action(another,'issue',0)
        another.refresh_from_db(); self.book.refresh_from_db()
        self.assertEqual((another.status,self.book.available),('draft',0))
        self.action(loan,'return_loan',1)
        self.book.refresh_from_db(); loan.refresh_from_db()
        self.assertEqual((loan.status,self.book.available),('returned',1))
