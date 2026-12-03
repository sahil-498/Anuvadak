"""Copied into a generated project and run by Django's test runner."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier

from django.contrib.auth.models import Group, User
from django.db import close_old_connections, connection
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from core.models import AppforgeTransitionAudit, LeaveRequest


class LeaveHTTPTests(TestCase):
    def setUp(self):
        self.employee = User.objects.create_user("employee", password="test")
        self.other = User.objects.create_user("other", password="test")
        self.manager = User.objects.create_user("manager", password="test")
        employee_group = Group.objects.create(name="employee")
        manager_group = Group.objects.create(name="manager")
        employee_group.user_set.add(self.employee, self.other)
        manager_group.user_set.add(self.manager)
        self.client.force_login(self.employee)

    def create_leave(self, owner=None, **kwargs):
        return LeaveRequest.objects.create(
            appforge_owner=owner or self.employee, start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 2), **kwargs)

    def action(self, obj, name, revision=0):
        return self.client.post(reverse("leaverequest_transition", kwargs={"pk": obj.pk, "action": name}),
                                {"revision": revision})

    def test_create_rules_state_and_owner_are_server_controlled(self):
        url = reverse("leaverequest_create")
        invalid = self.client.post(url, {"start_date": "2026-02-03", "end_date": "2026-02-01",
                                         "status": "approved", "appforge_owner": self.other.pk})
        self.assertContains(invalid, "End date must be on or after start date.")
        self.assertFalse(LeaveRequest.objects.exists())
        response = self.client.post(url, {"start_date": "2026-02-01", "end_date": "2026-02-03",
                                          "status": "approved", "appforge_owner": self.other.pk})
        self.assertEqual(response.status_code, 302)
        obj = LeaveRequest.objects.get()
        self.assertEqual((obj.status, obj.appforge_owner_id), ("draft", self.employee.pk))

    def test_scope_report_and_transitions(self):
        own = self.create_leave()
        other = self.create_leave(self.other, status="submitted")
        for suffix in ("detail", "update", "delete"):
            self.assertEqual(self.client.get(reverse("leaverequest_" + suffix, kwargs={"pk": other.pk})).status_code, 404)
        self.assertEqual(self.action(other, "approve").status_code, 404)
        listed = self.client.get(reverse("leaverequest_list"))
        self.assertEqual(list(listed.context["object_list"]), [own])
        report = self.client.get(reverse("business_report", args=["pending_requests"]))
        self.assertContains(report, "<td>0</td>", html=True)
        self.action(own, "approve")
        own.refresh_from_db()
        self.assertEqual(own.status, "draft")
        self.action(own, "submit")
        self.action(own, "submit")
        own.refresh_from_db()
        self.assertEqual((own.status, own.appforge_revision), ("submitted", 1))
        self.assertEqual(AppforgeTransitionAudit.objects.filter(object_pk=own.pk).count(), 1)
        self.assertContains(self.client.get(reverse("business_report", args=["pending_requests"])), "<td>1</td>", html=True)
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(reverse("business_report", args=["pending_requests"])), "<td>2</td>", html=True)
        self.action(own, "reject", revision=1)
        own.refresh_from_db()
        self.assertEqual(own.status, "submitted")
        self.assertEqual(AppforgeTransitionAudit.objects.filter(object_pk=own.pk).count(), 1)
        self.action(own, "approve", revision=1)
        own.refresh_from_db()
        self.assertEqual(own.status, "approved")
        audit = AppforgeTransitionAudit.objects.get(object_pk=own.pk, transition="approve")
        self.assertEqual((audit.actor_id, audit.previous_state, audit.new_state),
                         (self.manager.pk, "submitted", "approved"))

    def test_transition_requires_post_and_csrf(self):
        obj = self.create_leave()
        url = reverse("leaverequest_transition", kwargs={"pk": obj.pk, "action": "submit"})
        self.assertEqual(self.client.get(url).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.employee)
        self.assertEqual(csrf_client.post(url, {"revision": 0}).status_code, 403)

    def test_manager_can_reject_only_with_reason(self):
        obj = self.create_leave(status="submitted")
        self.client.force_login(self.manager)
        self.action(obj, "reject")
        obj.refresh_from_db()
        self.assertEqual(obj.status, "submitted")
        self.assertFalse(AppforgeTransitionAudit.objects.filter(object_pk=obj.pk).exists())
        response = self.client.post(reverse("leaverequest_update", args=[obj.pk]), {
            "start_date": "2026-01-01", "end_date": "2026-01-02", "rejection_reason": "Insufficient cover"})
        self.assertEqual(response.status_code, 302)
        obj.refresh_from_db()
        self.action(obj, "reject", revision=obj.appforge_revision)
        obj.refresh_from_db()
        self.assertEqual((obj.status, obj.rejection_reason), ("rejected", "Insufficient cover"))
        self.assertEqual(AppforgeTransitionAudit.objects.get(object_pk=obj.pk).new_state, "rejected")


class SQLiteClaimTests(TransactionTestCase):
    def test_two_connections_cannot_claim_the_same_revision(self):
        if connection.vendor != "sqlite":
            self.fail("This test requires SQLite")
        employee = User.objects.create_user("concurrent", password="test")
        group = Group.objects.create(name="employee")
        group.user_set.add(employee)
        obj = LeaveRequest.objects.create(appforge_owner=employee, start_date=date(2026, 1, 1),
                                          end_date=date(2026, 1, 2))
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(employee)
        barrier = Barrier(2)
        url = reverse("leaverequest_transition", kwargs={"pk": obj.pk, "action": "submit"})

        def submit(client):
            close_old_connections()
            connection.ensure_connection()
            connection_id = id(connection.connection)
            barrier.wait(timeout=10)
            response = client.post(url, {"revision": 0})
            close_old_connections()
            return connection_id, response.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, clients))
        self.assertNotEqual(results[0][0], results[1][0])
        self.assertTrue(all(status == 302 for _, status in results), results)
        obj.refresh_from_db()
        self.assertEqual((obj.status, obj.appforge_revision), ("submitted", 1))
        self.assertEqual(AppforgeTransitionAudit.objects.filter(object_pk=obj.pk).count(), 1)
