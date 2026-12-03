"""
Generic pagination and search tests generated from the spec.
Works for any AppForge-generated project that has at least one text-searchable entity.
"""
from django.test import TestCase
from django.urls import reverse
from django.contrib.auth.models import User

from core.registry import ENTITY_REGISTRY
from core import models as m


def _first_text_entity():
    """Return the first entity that has a text field (for search test)."""
    for entity in ENTITY_REGISTRY:
        if entity.text_fields:
            return entity
    return None


class PaginationAndSearchTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser(username="adminuser", password="pw")

    def test_list_view_returns_200(self):
        """All entity list views should return 200 for a superuser."""
        self.client.force_login(self.admin_user)
        for entity in ENTITY_REGISTRY:
            response = self.client.get(reverse(entity.list_url_name))
            self.assertEqual(
                response.status_code,
                200,
                msg=f"{entity.name} list should return 200 for superuser",
            )

    def test_search_returns_200(self):
        """Search with ?q= on text-searchable entities should return 200."""
        self.client.force_login(self.admin_user)
        entity = _first_text_entity()
        if entity is None:
            return  # no text fields to search
        response = self.client.get(reverse(entity.list_url_name) + "?q=test")
        self.assertEqual(response.status_code, 200)

    def test_search_context_key(self):
        """search_query context key should be present on list views."""
        self.client.force_login(self.admin_user)
        entity = _first_text_entity()
        if entity is None:
            return
        response = self.client.get(reverse(entity.list_url_name) + "?q=searchterm")
        self.assertEqual(response.status_code, 200)
        self.assertIn("search_query", response.context)
        self.assertEqual(response.context["search_query"], "searchterm")
