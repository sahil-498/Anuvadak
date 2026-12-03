from django.test import TestCase
from django.urls import reverse

from core.registry import ENTITY_REGISTRY


class UrlsTests(TestCase):
    def test_auth_urls_reverse(self):
        # Auth URLs
        self.assertEqual(reverse("login"), "/accounts/login/")
        self.assertEqual(reverse("logout"), "/accounts/logout/")
        self.assertEqual(reverse("signup"), "/accounts/signup/")
        self.assertEqual(reverse("password_reset"), "/accounts/password-reset/")
        self.assertEqual(reverse("password_reset_done"), "/accounts/password-reset/done/")
        self.assertEqual(reverse("password_reset_complete"), "/accounts/reset/done/")
        self.assertEqual(
            reverse("password_reset_confirm", kwargs={"uidb64": "uid", "token": "tok"}),
            "/accounts/reset/uid/tok/"
        )

    def test_core_urls_reverse(self):
        # Core URLs
        self.assertEqual(reverse("dashboard"), "/")

        for entity in ENTITY_REGISTRY:
            s = entity.model_name
            self.assertEqual(reverse(f"{s}_list"), f"/{s}/")
            self.assertEqual(reverse(f"{s}_create"), f"/{s}/new/")
            self.assertEqual(reverse(f"{s}_detail", kwargs={"pk": 1}), f"/{s}/1/")
            self.assertEqual(reverse(f"{s}_update", kwargs={"pk": 1}), f"/{s}/1/edit/")
            self.assertEqual(reverse(f"{s}_delete", kwargs={"pk": 1}), f"/{s}/1/delete/")
            self.assertEqual(reverse(entity.list_url_name), f"/{s}/")
            self.assertEqual(reverse(entity.create_url_name), f"/{s}/new/")
            self.assertEqual(reverse(entity.detail_url_name, kwargs={"pk": 1}), f"/{s}/1/")
            self.assertEqual(reverse(entity.update_url_name, kwargs={"pk": 1}), f"/{s}/1/edit/")
            self.assertEqual(reverse(entity.delete_url_name, kwargs={"pk": 1}), f"/{s}/1/delete/")
