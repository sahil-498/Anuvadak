from django.test import TestCase
from django.urls import reverse
from django.contrib.auth.models import User

class AuthTests(TestCase):
    def test_signup_redirect(self):
        url = reverse("signup")
        data = {
            "username": "newuser",
            "password1": "testpass123",
            "password2": "testpass123"
        }
        response = self.client.post(url, data)
        self.assertRedirects(response, reverse("dashboard"))
        
        user = User.objects.get(username="newuser")
        self.assertTrue(user.is_authenticated)

    def test_login_redirect(self):
        User.objects.create_user(username="testuser", password="testpass123")
        url = reverse("login")
        response = self.client.post(url, {"username": "testuser", "password": "testpass123"})
        
        # Django's default redirect for LoginView is defined by LOGIN_REDIRECT_URL (which is "/")
        # or the "next" parameter.
        self.assertRedirects(response, reverse("dashboard"))
