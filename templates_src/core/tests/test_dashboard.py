"""
Generic dashboard tests generated from the spec.
Works for any AppForge-generated project.
"""
from django.test import TestCase
from django.urls import reverse
from django.contrib.auth.models import User, Group

from core.registry import ENTITY_REGISTRY, ROLE_LIST


class DashboardTests(TestCase):
    def setUp(self):
        self.groups = {}
        self.role_users = {}
        for role in ROLE_LIST:
            grp = Group.objects.create(name=role)
            self.groups[role] = grp
            u = User.objects.create_user(username=f"user_{role}", password="pw")
            u.groups.add(grp)
            self.role_users[role] = u

        self.admin_user = User.objects.create_superuser(username="adminsuper", password="pw")
        self.norole_user = User.objects.create_user(username="norole", password="pw")

    def test_dashboard_login_required(self):
        response = self.client.get(reverse("dashboard"))
        self.assertIn(response.status_code, [302, 301])

    def test_dashboard_accessible_to_authenticated(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)

    def test_dashboard_shows_all_for_superuser(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("dashboard"))
        cards = response.context["cards"]
        self.assertEqual(len(cards), len(ENTITY_REGISTRY))

    def test_dashboard_shows_correct_entities_per_role(self):
        for role, user in self.role_users.items():
            self.client.force_login(user)
            response = self.client.get(reverse("dashboard"))
            cards = response.context["cards"]
            expected = [e for e in ENTITY_REGISTRY if "r" in e.permissions.get(role, "")]
            self.assertEqual(
                len(cards),
                len(expected),
                msg=f"Role {role!r}: expected {len(expected)} entities, got {len(cards)}",
            )

    def test_dashboard_norole_sees_nothing(self):
        self.client.force_login(self.norole_user)
        response = self.client.get(reverse("dashboard"))
        cards = response.context["cards"]
        self.assertEqual(len(cards), 0)
