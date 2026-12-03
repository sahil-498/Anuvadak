import os
from unittest.mock import patch
from io import StringIO
from django.test import TestCase
from django.core.management import CommandError, call_command
from django.contrib.auth.models import User, Group

from core.registry import ROLE_LIST


class SetupRolesTests(TestCase):
    @patch.dict(os.environ, {"ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": "synthetic violet ferry 48"})
    def test_setup_roles_idempotency(self):
        # Run first time
        out = StringIO()
        call_command("setup_roles", stdout=out)

        # Check that it created the correct number of groups and the admin user
        self.assertEqual(Group.objects.count(), len(ROLE_LIST))
        self.assertTrue(User.objects.filter(username="admin").exists())

        first_output = out.getvalue()

        # Run second time
        out2 = StringIO()
        call_command("setup_roles", stdout=out2)

        second_output = out2.getvalue()

        # Second run should just update, not duplicate groups or users
        self.assertEqual(Group.objects.count(), len(ROLE_LIST))
        users = User.objects.filter(username="admin")
        self.assertEqual(users.count(), 1)

        self.assertIn("already exists", second_output)

    @patch.dict(os.environ, {"ADMIN_USERNAME": "", "ADMIN_PASSWORD": ""})
    def test_no_default_admin_password(self):
        call_command("setup_roles", stdout=StringIO())
        self.assertEqual(Group.objects.count(), len(ROLE_LIST))
        self.assertFalse(User.objects.filter(is_superuser=True).exists())

    @patch.dict(os.environ, {"ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": "password"})
    def test_weak_bootstrap_password_is_rejected(self):
        with self.assertRaisesMessage(CommandError, "ADMIN_PASSWORD failed validation"):
            call_command("setup_roles", stdout=StringIO())
        self.assertFalse(User.objects.filter(is_superuser=True).exists())
