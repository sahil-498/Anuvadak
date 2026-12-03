from django.test import TestCase
from django.urls import reverse
from django.contrib.auth.models import User, Group

class DashboardTests(TestCase):
    def setUp(self):
        self.member_group = Group.objects.create(name="member")
        self.member_user = User.objects.create_user(username="memberuser", password="pw")
        self.member_user.groups.add(self.member_group)
        
        self.admin_user = User.objects.create_superuser(username="adminuser", password="pw")
        self.norole_user = User.objects.create_user(username="norole", password="pw")

    def test_dashboard_shows_only_viewable_entities(self):
        # Admin can view all 4 (Author, Book, Member, Loan)
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("dashboard"))
        cards = response.context["cards"]
        self.assertEqual(len(cards), 4)

        # Member can view 3 (Author, Book, Loan)
        self.client.force_login(self.member_user)
        response = self.client.get(reverse("dashboard"))
        cards = response.context["cards"]
        entities = [card["entity"].name for card in cards]
        self.assertEqual(len(entities), 3)
        self.assertIn("Book", entities)
        self.assertIn("Author", entities)
        self.assertIn("Loan", entities)
        self.assertNotIn("Member", entities)
        
        # Norole user sees 0
        self.client.force_login(self.norole_user)
        response = self.client.get(reverse("dashboard"))
        cards = response.context["cards"]
        self.assertEqual(len(cards), 0)
