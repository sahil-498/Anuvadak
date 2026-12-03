from unittest.mock import patch

from django.contrib.auth.models import Group, Permission, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from core.registry import APP_NAME, ENTITY_REGISTRY, ROLE_LIST


class AdminAccountsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with patch.dict("os.environ", {"ADMIN_USERNAME": "", "ADMIN_PASSWORD": ""}):
            call_command("setup_roles")
        cls.root = User.objects.create_superuser("root", password="StrongPassword123!")
        cls.staff = User.objects.create_user("staff", password="StrongPassword123!", is_staff=True)
        cls.staff.user_permissions.add(*Permission.objects.filter(content_type__app_label="auth"))
        cls.other_group = Group.objects.create(name="outside_spec")

    def test_superuser_index_and_user_lifecycle(self):
        self.client.force_login(self.root)
        page = self.client.get(reverse("admin:index"))
        self.assertContains(page, APP_NAME + " administration")
        self.assertContains(page, reverse("admin:auth_user_changelist"))
        self.assertContains(page, reverse("admin:auth_group_changelist"))
        for entity in ENTITY_REGISTRY:
            self.assertContains(page, reverse("admin:core_" + entity.model_name + "_changelist"))
        self.assertContains(page, "Database configuration and migrations are managed in deployment.")
        response = self.client.post(reverse("admin:auth_user_add"), {
            "username": "operator", "password1": "StrongPassword123!", "password2": "StrongPassword123!",
            "usable_password": "true", "_save": "Save",
        })
        self.assertEqual(response.status_code, 302, str(response.context["adminform"].form.errors) if response.status_code == 200 else response.content[:4000])
        user = User.objects.get(username="operator")
        self.assertTrue(user.check_password("StrongPassword123!"))
        role = Group.objects.get(name=ROLE_LIST[0])
        url = reverse("admin:auth_user_change", args=[user.pk])
        response = self.client.post(url, {"username": user.username, "date_joined_0": "2026-01-01", "date_joined_1": "12:00:00", "groups": [role.pk], "is_active": "on", "_save": "Save"})
        self.assertEqual(response.status_code, 302, str(response.context["adminform"].form.errors) if response.status_code == 200 else response.content[:4000])
        user.refresh_from_db()
        self.assertEqual(list(user.groups.all()), [role])
        response = self.client.post(url, {"username": user.username, "date_joined_0": "2026-01-01", "date_joined_1": "12:00:00", "groups": [self.other_group.pk], "_save": "Save"})
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(list(user.groups.all()), [role])
        response = self.client.post(url, {"username": user.username, "date_joined_0": "2026-01-01", "date_joined_1": "12:00:00", "groups": [role.pk], "_save": "Save"})
        self.assertEqual(response.status_code, 302, str(response.context["adminform"].form.errors) if response.status_code == 200 else response.content[:4000])
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        response = self.client.post(reverse("admin:auth_user_password_change", args=[user.pk]), {
            "password1": "NewStrongPassword456!", "password2": "NewStrongPassword456!", "_save": "Save",
        })
        self.assertEqual(response.status_code, 302, str(response.context["adminform"].form.errors) if response.status_code == 200 else response.content[:4000])
        user.refresh_from_db()
        self.assertTrue(user.check_password("NewStrongPassword456!"))
        self.assertEqual(self.client.get(reverse("admin:auth_group_add")).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:auth_group_change", args=[role.pk]), {"name": "changed"}).status_code, 403)

    def test_staff_with_auth_permissions_cannot_escalate(self):
        self.client.force_login(self.staff)
        page = self.client.get(reverse("admin:index"))
        self.assertNotContains(page, reverse("admin:auth_user_changelist"))
        for url in (reverse("admin:auth_user_changelist"), reverse("admin:auth_user_add"),
                    reverse("admin:auth_user_change", args=[self.staff.pk]),
                    reverse("admin:auth_user_password_change", args=[self.root.pk]),
                    reverse("admin:auth_group_changelist"), reverse("admin:auth_group_add")):
            self.assertEqual(self.client.get(url).status_code, 403, url)
            self.assertEqual(self.client.post(url, {"is_superuser": "on", "is_staff": "on"}).status_code, 403, url)
        self.staff.refresh_from_db()
        self.assertFalse(self.staff.is_superuser)

    def test_staff_business_index_uses_spec_permissions(self):
        self.staff.groups.add(Group.objects.get(name=ROLE_LIST[0]))
        self.client.force_login(self.staff)
        page = self.client.get(reverse("admin:index"))
        for entity in ENTITY_REGISTRY:
            url = reverse("admin:core_" + entity.model_name + "_changelist")
            if "r" in entity.permissions.get(ROLE_LIST[0], ""):
                self.assertContains(page, url)
            else:
                self.assertNotContains(page, url)
                self.assertEqual(self.client.get(url).status_code, 403)
