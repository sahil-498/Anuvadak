import sys
from io import StringIO
from django.test import TestCase
from django.core.management import call_command
from django.contrib.auth.models import User, Group

class SetupRolesTests(TestCase):
    def test_setup_roles_idempotency(self):
        # Run first time
        out = StringIO()
        sys.stdout = out
        call_command("setup_roles", stdout=out)
        
        # Check that it created groups and admin
        self.assertEqual(Group.objects.count(), 3)
        self.assertTrue(User.objects.filter(username="admin").exists())
        
        first_output = out.getvalue()
        
        # Run second time
        out2 = StringIO()
        sys.stdout = out2
        call_command("setup_roles", stdout=out2)
        
        second_output = out2.getvalue()
        
        sys.stdout = sys.__stdout__
        
        # Second run should just update, not duplicate groups or users
        self.assertEqual(Group.objects.count(), 3)
        users = User.objects.filter(username="admin")
        self.assertEqual(users.count(), 1)
        
        self.assertIn("already exists", second_output)
