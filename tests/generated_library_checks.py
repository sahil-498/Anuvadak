from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth.models import Group, User
from django.db import close_old_connections, connection
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from core.models import AppforgeTransitionAudit, Book, CirculationEvent, Loan


class CirculationTests(TestCase):
    def setUp(self):
        self.librarian = User.objects.create_user("librarian", password="test")
        self.assistant = User.objects.create_user("assistant", password="test")
        Group.objects.create(name="librarian").user_set.add(self.librarian)
        Group.objects.create(name="assistant").user_set.add(self.assistant)
        self.client.force_login(self.librarian)
        self.book = Book.objects.create(title="Book", available=1)
        self.loan = Loan.objects.create(book=self.book)

    def action(self, name, revision):
        return self.client.post(reverse("loan_transition", kwargs={"pk": self.loan.pk, "action": name}), {"revision": revision})

    def test_issue_and_return_once(self):
        self.action("issue", 0)
        self.book.refresh_from_db()
        self.loan.refresh_from_db()
        self.assertEqual((self.book.available, self.loan.status), (0, "issued"))
        self.assertEqual(CirculationEvent.objects.filter(loan=self.loan, action="issued").count(), 1)
        self.action("return_loan", 1)
        self.action("return_loan", 1)
        self.book.refresh_from_db()
        self.loan.refresh_from_db()
        self.assertEqual((self.book.available, self.loan.status), (1, "returned"))
        self.assertEqual(AppforgeTransitionAudit.objects.filter(object_pk=self.loan.pk, entity="Loan").count(), 2)

    def test_stock_guard_and_effect_failure_roll_back_everything(self):
        self.book.available = 0
        self.book.save()
        self.action("issue", 0)
        self.loan.refresh_from_db()
        self.assertEqual((self.loan.status, self.loan.appforge_revision), ("draft", 0))
        self.assertFalse(CirculationEvent.objects.exists())
        self.assertFalse(AppforgeTransitionAudit.objects.exists())
        self.book.available = 1
        self.book.save()
        self.client.force_login(self.assistant)
        self.action("issue", 0)  # assistant may adjust stock but cannot create the event
        self.loan.refresh_from_db()
        self.book.refresh_from_db()
        self.assertEqual((self.loan.status, self.loan.appforge_revision, self.book.available), ("draft", 0, 1))
        self.assertFalse(CirculationEvent.objects.exists())
        self.assertFalse(AppforgeTransitionAudit.objects.exists())


class SQLiteStockTests(TransactionTestCase):
    def test_two_connections_cannot_issue_one_copy_twice(self):
        self.assertEqual(connection.vendor, "sqlite")
        user = User.objects.create_user("worker", password="test")
        Group.objects.create(name="librarian").user_set.add(user)
        book = Book.objects.create(title="One copy", available=1)
        loans = [Loan.objects.create(book=book), Loan.objects.create(book=book)]
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(user)
        barrier = Barrier(2)

        def issue(index):
            close_old_connections()
            connection.ensure_connection()
            identifier = id(connection.connection)
            barrier.wait(timeout=10)
            url = reverse("loan_transition", kwargs={"pk": loans[index].pk, "action": "issue"})
            response = clients[index].post(url, {"revision": 0})
            close_old_connections()
            return identifier, response.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(issue, range(2)))
        self.assertNotEqual(results[0][0], results[1][0])
        self.assertTrue(all(status == 302 for _, status in results), results)
        book.refresh_from_db()
        self.assertEqual(book.available, 0)
        self.assertEqual(Loan.objects.filter(status="issued").count(), 1)
        self.assertEqual(CirculationEvent.objects.count(), 1)
        self.assertEqual(AppforgeTransitionAudit.objects.filter(entity="Loan").count(), 1)
