"""Execute explicitly declared task and denial scenarios in a generated app."""
import json
from pathlib import Path

from django.apps import apps
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

CASE = json.loads(Path(__file__).with_name("catalog_task.json").read_text(encoding="utf-8"))


class CatalogTaskTests(TestCase):
    def setUp(self):
        self.refs = {}
        self.writer = self.make_user("writer", CASE["roles"][0])
        self.peer = self.make_user("peer", CASE["roles"][0])
        self.manager = self.make_user("manager", CASE["roles"][1])
        self.outsider = self.make_user("outsider")
        for entity, reference, fields in CASE["seed"]:
            model = apps.get_model("core", entity)
            self.refs[reference] = model.objects.create(**self.resolve(fields)).pk
        self.model = apps.get_model("core", CASE["entity"])
        self.slug = self.model._meta.model_name
        self.payload = self.resolve(CASE["create"])

    @staticmethod
    def make_user(username, role=None):
        user = User.objects.create_user(username)
        if role:
            Group.objects.get_or_create(name=role)[0].user_set.add(user)
        return user

    def resolve(self, fields):
        return {
            key + "_id" if isinstance(value, str) and value.startswith("$") else key:
            self.refs[value[1:]] if isinstance(value, str) and value.startswith("$") else value
            for key, value in fields.items()
        }

    def form_data(self):
        return {key.removesuffix("_id"): value for key, value in self.payload.items()}

    def url(self, view, **kwargs):
        return reverse(f"{self.slug}_{view}", kwargs=kwargs)

    def test_main_task_validation_and_permissions(self):
        self.client.force_login(self.writer)
        data = self.form_data()
        for changes, message in CASE.get("invalid", []):
            response = self.client.post(self.url("create"), {**data, **changes})
            self.assertContains(response, message)
            self.assertFalse(self.model.objects.exists())
        response = self.client.post(self.url("create"), data)
        self.assertEqual(response.status_code, 302, response.content[:2000])
        item = self.model.objects.get()
        self.assertEqual(self.client.get(self.url("detail", pk=item.pk)).status_code, 200)
        if CASE.get("unique"):
            self.assertEqual(self.client.post(self.url("create"), data).status_code, 200)
            self.assertEqual(self.model.objects.count(), 1)

        self.client.force_login(self.outsider)
        self.assertRedirects(self.client.get(self.url("detail", pk=item.pk)), reverse("dashboard"))
        self.assertRedirects(self.client.post(self.url("delete", pk=item.pk)), reverse("dashboard"))
        self.assertTrue(self.model.objects.filter(pk=item.pk).exists())

        if CASE.get("owned"):
            self.client.force_login(self.peer)
            self.assertEqual(self.client.get(self.url("detail", pk=item.pk)).status_code, 404)
            rows = self.client.get(self.url("list"), {"q": CASE["search"]}).context["object_list"]
            self.assertNotIn(item, list(rows))
            response = self.client.post(self.url("transition", pk=item.pk, action=CASE["workflow"][1]),
                                        {"revision": 0})
            self.assertEqual(response.status_code, 404)

        if "workflow" in CASE:
            self.check_workflow(item)
        else:
            self.check_update(item, data)

    def check_update(self, item, data):
        field, changed = CASE["update"]
        before = getattr(item, field)
        self.assertNotEqual(before, changed)
        self.client.force_login(self.writer)
        response = self.client.post(self.url("update", pk=item.pk), {**data, field: changed})
        self.assertRedirects(response, reverse("dashboard"))
        item.refresh_from_db()
        self.assertEqual(getattr(item, field), before)
        self.client.force_login(self.manager)
        response = self.client.post(self.url("update", pk=item.pk), {**data, field: changed})
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(getattr(item, field), changed)

    def check_workflow(self, item):
        initial, submit, middle, decide, final = CASE["workflow"]
        def post(user, action, revision, expected):
            self.client.force_login(user)
            response = self.client.post(self.url("transition", pk=item.pk, action=action),
                                        {"revision": revision})
            self.assertEqual(response.status_code, 302)
            item.refresh_from_db()
            self.assertEqual((item.status, item.appforge_revision), expected)
        post(self.manager, decide, 0, (initial, 0))
        post(self.writer, submit, 0, (middle, 1))
        self.client.force_login(self.manager)
        self.client.post(self.url("delete", pk=item.pk))
        self.assertTrue(self.model.objects.filter(pk=item.pk).exists())
        post(self.writer, decide, 1, (middle, 1))
        post(self.manager, decide, 0, (middle, 1))
        post(self.manager, decide, 1, (final, 2))
        post(self.manager, decide, 2, (final, 2))
