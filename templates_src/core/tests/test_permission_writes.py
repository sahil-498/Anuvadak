"""Denied requests must stop before reading or mutating entity records."""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core import models
from core.registry import ENTITY_REGISTRY
from core.views import EntityCreateView, EntityUpdateView, EntityDeleteView


class PermissionWriteTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="denied_writer", password="pw")

    def test_denied_posts_never_reach_write_handlers(self):
        self.client.force_login(self.user)
        for entity in ENTITY_REGISTRY:
            for view, url_name, kwargs in (
                (EntityCreateView, entity.create_url_name, {}),
                (EntityUpdateView, entity.update_url_name, {"pk": 99999}),
                (EntityDeleteView, entity.delete_url_name, {"pk": 99999}),
            ):
                with self.subTest(entity=entity.name, view=view.__name__):
                    model = getattr(models, entity.name)
                    before = model.objects.count()
                    with patch.object(view, "post", side_effect=AssertionError("Unauthorized write executed")) as handler:
                        response = self.client.post(reverse(url_name, kwargs=kwargs), {"name": "unauthorized"})
                    handler.assert_not_called()
                    self.assertRedirects(response, reverse("dashboard"))
                    self.assertEqual(model.objects.count(), before)

    def test_anonymous_posts_never_reach_write_handlers(self):
        entity = ENTITY_REGISTRY[0]
        with patch.object(EntityCreateView, "post", side_effect=AssertionError("Anonymous write executed")) as handler:
            response = self.client.post(reverse(entity.create_url_name), {})
        handler.assert_not_called()
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_denied_detail_does_not_lookup_missing_record(self):
        self.client.force_login(self.user)
        for entity in ENTITY_REGISTRY:
            response = self.client.get(reverse(entity.detail_url_name, kwargs={"pk": 99999}))
            self.assertRedirects(response, reverse("dashboard"))
