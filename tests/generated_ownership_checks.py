from datetime import date
from decimal import Decimal

from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase
from django.urls import reverse

from core.models import LeaveRequest, Note


class OwnershipHTTPTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("staff", password="test", is_staff=True)
        self.other = User.objects.create_user("other", password="test")
        group = Group.objects.create(name="employee")
        group.user_set.add(self.user, self.other)
        group.permissions.set(Permission.objects.filter(content_type__app_label="core"))
        self.own = LeaveRequest.objects.create(appforge_owner=self.user, start_date=date(2026, 1, 1), end_date=date(2026, 1, 2))
        self.hidden = LeaveRequest.objects.create(appforge_owner=self.other, start_date=date(2026, 2, 1), end_date=date(2026, 2, 2))
        self.client.force_login(self.user)

    def test_foreign_key_choices_and_forged_values_are_scoped(self):
        url = reverse("note_create")
        form = self.client.get(url).context["form"]
        self.assertEqual(list(form.fields["leave"].queryset), [self.own])
        response = self.client.post(url, {"title": "forged", "leave": self.hidden.pk})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Note.objects.exists())
        response = self.client.post(url, {"title": "allowed", "leave": self.own.pk})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Note.objects.get().leave, self.own)

    def test_related_display_and_admin_follow_scope(self):
        note = Note.objects.create(title="visible", leave=self.hidden)
        response = self.client.get(reverse("note_detail", kwargs={"pk": note.pk}))
        self.assertIsNone(dict(response.context["fields_data"])["Leave"])
        form = self.client.get(reverse("admin:core_note_add")).context["adminform"].form
        self.assertEqual(list(form.fields["leave"].queryset), [self.own])
        response = self.client.post(reverse("admin:core_note_add"), {"title": "forged", "leave": self.hidden.pk, "_save": "Save"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Note.objects.filter(title="forged").exists())
        self.assertEqual(self.client.get(reverse("admin:core_leaverequest_change", args=[self.hidden.pk])).status_code, 302)
        form = self.client.get(reverse("admin:core_leaverequest_change", args=[self.own.pk])).context["adminform"].form
        self.assertNotIn("status", form.fields)
        self.assertNotIn("appforge_owner", form.fields)
        url = reverse("admin:core_leaverequest_change", args=[self.own.pk])
        response = self.client.post(url, {"start_date": "2026-02-03", "end_date": "2026-02-01",
                                          "status": "approved", "appforge_owner": self.other.pk, "_save": "Save"})
        self.assertContains(response, "End date must be on or after start date.")
        self.own.refresh_from_db()
        self.assertEqual((self.own.status, self.own.appforge_owner_id), ("draft", self.user.pk))

    def test_sum_average_and_month_groups_exclude_other_owners(self):
        self.own.days = Decimal("2.2500")
        self.own.save()
        self.hidden.days = Decimal("99.0000")
        self.hidden.save()
        rows = self.client.get(reverse("business_report", args=["monthly_days"])).context["rows"]
        self.assertEqual(rows, [(date(2026, 1, 1), Decimal("2.25"))])
        rows = self.client.get(reverse("business_report", args=["average_days"])).context["rows"]
        self.assertEqual(rows[0][1], Decimal("2.25"))
        self.client.force_login(User.objects.create_user("unassigned", password="test"))
        self.assertEqual(self.client.get(reverse("business_report", args=["average_days"])).status_code, 403)
