"""
Generic permission tests generated from the spec.
Works for any AppForge-generated project.
"""
from django.test import TestCase
from django.urls import reverse
from django.contrib.auth.models import User, Group

from core.registry import ENTITY_REGISTRY, ROLE_LIST


class PermissionsTests(TestCase):
    def setUp(self):
        self.norole_user = User.objects.create_user(username="norole", password="pw")
        self.superuser = User.objects.create_superuser(username="superusertest", password="pw")

        # Create groups for every role
        self.groups = {}
        self.role_users = {}
        for role in ROLE_LIST:
            grp = Group.objects.create(name=role)
            self.groups[role] = grp
            u = User.objects.create_user(username=f"user_{role}", password="pw")
            u.groups.add(grp)
            self.role_users[role] = u

    def test_unauthenticated_redirects_to_login(self):
        if not ENTITY_REGISTRY:
            return
        entity = ENTITY_REGISTRY[0]
        response = self.client.get(reverse(entity.list_url_name))
        # Should redirect to login
        self.assertIn(response.status_code, [302, 301])

    def test_norole_user_redirected_on_all_entities(self):
        self.client.force_login(self.norole_user)
        for entity in ENTITY_REGISTRY:
            response = self.client.get(reverse(entity.list_url_name))
            # No role means no 'r' permission on any entity → redirect to dashboard
            self.assertRedirects(
                response,
                reverse("dashboard"),
                msg_prefix=f"Entity: {entity.name}",
            )

    def test_superuser_can_access_all_lists(self):
        self.client.force_login(self.superuser)
        for entity in ENTITY_REGISTRY:
            response = self.client.get(reverse(entity.list_url_name))
            self.assertEqual(
                response.status_code,
                200,
                msg=f"Superuser should access {entity.name} list",
            )

    def test_role_r_permission_allows_list_view(self):
        for entity in ENTITY_REGISTRY:
            for role, user in self.role_users.items():
                has_r = "r" in entity.permissions.get(role, "")
                self.client.force_login(user)
                response = self.client.get(reverse(entity.list_url_name))
                if has_r:
                    self.assertEqual(
                        response.status_code,
                        200,
                        msg=f"Role {role!r} should view {entity.name} list",
                    )
                else:
                    self.assertRedirects(
                        response,
                        reverse("dashboard"),
                        msg_prefix=f"Role {role!r} should NOT view {entity.name} list",
                    )

    def test_role_without_c_cannot_access_create(self):
        for entity in ENTITY_REGISTRY:
            for role, user in self.role_users.items():
                has_c = "c" in entity.permissions.get(role, "")
                self.client.force_login(user)
                response = self.client.get(reverse(entity.create_url_name))
                if not has_c:
                    self.assertRedirects(
                        response,
                        reverse("dashboard"),
                        msg_prefix=f"Role {role!r} should NOT create {entity.name}",
                    )
