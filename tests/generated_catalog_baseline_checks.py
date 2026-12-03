"""Copied into a generated app; exercises real views with task-specific roles."""
import json
from datetime import date, datetime
from pathlib import Path
from django import forms
from django.contrib.auth.models import Group, User
from django.db import models
from django.test import TestCase
from django.urls import reverse
from core import models as core_models
from core.forms import FORM_REGISTRY

CASE=json.loads((Path(__file__).parent/'baseline_case.json').read_text(encoding='utf8'))

class CatalogRecordTests(TestCase):
    def setUp(self):
        self.writer=User.objects.create_user('writer',password='test')
        self.denied=User.objects.create_user('denied',password='test')
        Group.objects.get_or_create(name=CASE['writer'])[0].user_set.add(self.writer)
        Group.objects.get_or_create(name=CASE['denied_role'])[0].user_set.add(self.denied)
        self.client.force_login(self.writer)
        self.model=getattr(core_models,CASE['entity'])
        self.form_class=FORM_REGISTRY[CASE['entity']]
        self.sequence=0

    def make_related(self, model, ancestors=()):
        if model in ancestors: self.fail('Required cyclic foreign keys need explicit test data')
        self.sequence+=1; values={}
        for field in model._meta.concrete_fields:
            if field.primary_key or not field.editable or field.blank or field.null or field.has_default(): continue
            if isinstance(field,models.ForeignKey): values[field.name]=self.make_related(field.remote_field.model,ancestors+(model,))
            elif field.choices: values[field.name]=field.choices[0][0]
            elif isinstance(field,models.DateTimeField): values[field.name]='2026-01-01 10:00:00'
            elif isinstance(field,models.DateField): values[field.name]='2026-01-01'
            elif isinstance(field,models.BooleanField): values[field.name]=False
            elif isinstance(field,(models.IntegerField,models.DecimalField,models.FloatField)): values[field.name]=1
            else: values[field.name]=('sample%d'%self.sequence)[:getattr(field,'max_length',255)]
        return model.objects.create(**values)

    def form_payload(self, entity=None, links=None):
        model = getattr(core_models, entity) if entity else self.model
        form = FORM_REGISTRY[model.__name__](user=self.writer)
        data = {}
        self.sequence += 1
        links = links or {}
        for name, field in form.fields.items():
            if name in links:
                data[name] = links[name].pk
                continue
            if not field.required: continue
            model_field=model._meta.get_field(name)
            if isinstance(model_field,models.ForeignKey): data[name]=self.make_related(model_field.remote_field.model).pk
            elif model_field.choices: data[name]=model_field.choices[0][0]
            elif isinstance(model_field,models.DateTimeField): data[name]='2026-01-01T10:00'
            elif isinstance(model_field,models.DateField): data[name]='2026-01-01'
            elif isinstance(model_field,models.BooleanField): data[name]='on'
            elif isinstance(model_field,(models.IntegerField,models.DecimalField,models.FloatField)): data[name]='1'
            else: data[name]=f'example{self.sequence}'
        return data

    def test_create_update_and_denied_direct_request(self):
        name=CASE['entity'].lower(); data=self.form_payload()
        response=self.client.post(reverse(name+'_create'),data)
        self.assertEqual(response.status_code,302, str(getattr(response,'context',None) and response.context.get('form').errors))
        record=self.model.objects.get()
        self.assertEqual(self.client.get(reverse(name+'_detail',args=[record.pk])).status_code,200)
        chosen=None
        for key in self.form_class(user=self.writer).fields:
            field=self.model._meta.get_field(key)
            if not isinstance(field,models.ForeignKey) and not field.choices and isinstance(field,(models.CharField,models.TextField)):
                chosen=key; data[key]='updated'; break
        if chosen is None:
            for key in self.form_class(user=self.writer).fields:
                field=self.model._meta.get_field(key)
                if field.choices and len(field.choices)>1:
                    chosen=key; data[key]=field.choices[1][0]; break
                if isinstance(field,(models.IntegerField,models.DecimalField,models.FloatField)):
                    chosen=key; data[key]='2'; break
                if isinstance(field,models.DateTimeField): chosen=key; data[key]='2026-02-01T10:00'; break
                if isinstance(field,models.DateField): chosen=key; data[key]='2026-02-01'; break
        self.assertIsNotNone(chosen,'No editable scalar field to verify update')
        expected_form=self.form_class(data,instance=record,user=self.writer)
        self.assertTrue(expected_form.is_valid(),str(expected_form.errors))
        expected=expected_form.cleaned_data[chosen]
        response=self.client.post(reverse(name+'_update',args=[record.pk]),data)
        self.assertEqual(response.status_code,302, str(getattr(response,'context',None) and response.context.get('form').errors))
        record.refresh_from_db(); value=getattr(record,chosen)
        self.assertEqual(value,expected)
        self.client.force_login(self.denied)
        if CASE['denied_action']=='delete':
            denied=self.client.post(reverse(name+'_delete',args=[record.pk]))
            self.assertRedirects(denied,reverse('dashboard'),fetch_redirect_response=False)
            self.assertTrue(self.model.objects.filter(pk=record.pk).exists())
        else:
            forged=dict(data); field=self.model._meta.get_field(chosen)
            if field.choices: forged[chosen]=field.choices[0][0]
            elif isinstance(field,models.DateTimeField): forged[chosen]='2026-03-01T10:00'
            elif isinstance(field,models.DateField): forged[chosen]='2026-03-01'
            elif isinstance(field,(models.IntegerField,models.DecimalField,models.FloatField)): forged[chosen]='3'
            else: forged[chosen]='blocked'
            denied=self.client.post(reverse(name+'_update',args=[record.pk]),forged)
            self.assertRedirects(denied,reverse('dashboard'),fetch_redirect_response=False)
            record.refresh_from_db(); self.assertEqual(getattr(record,chosen),value)
        if "account_scope" in CASE:
            self.check_account_scope(CASE["account_scope"])
        for scope in CASE.get("additional_account_scopes", []):
            self.check_account_scope(scope)

    def check_account_scope(self, scope):
        group = Group.objects.get_or_create(name=scope["role"])[0]
        role = scope["role"]
        first = User.objects.create_user(f"linked_a_{role}", is_staff=True)
        second = User.objects.create_user(f"linked_b_{role}")
        unlinked = User.objects.create_user(f"unlinked_{role}")
        group.user_set.add(first, second, unlinked)
        admin = User.objects.create_superuser(f"scope_admin_{role}", email="scope@example.test")
        records = {}
        self.client.force_login(self.writer)
        for entity, relation, parent in scope["records"]:
            model = getattr(core_models, entity)
            records[entity] = []
            for index in range(2):
                payload = self.form_payload(entity, {relation: records[parent][index]} if relation else {})
                previous = set(model.objects.values_list("pk", flat=True))
                response = self.client.post(reverse(f"{entity.lower()}_create"), payload)
                self.assertEqual(response.status_code, 302, response.content[:2000])
                row = model.objects.exclude(pk__in=previous).get()
                records[entity].append(row)
                self.assertEqual(self.client.get(reverse(f"{entity.lower()}_detail", args=[row.pk])).status_code, 200)

        root = scope["records"][0][0]
        self.client.force_login(admin)
        for row, user in zip(records[root], [first, second], strict=True):
            url = reverse(f"admin:core_{root.lower()}_change", args=[row.pk])
            payload = {key: value for key, value in forms.model_to_dict(row).items() if value is not None}
            response = self.client.post(url, {**payload, "appforge_account": user.pk, "_save": "Save"})
            self.assertEqual(response.status_code, 302)
            row.refresh_from_db()
            self.assertEqual(row.appforge_account_id, user.pk)

        for user, index in [(first, 0), (second, 1), (unlinked, None)]:
            self.client.force_login(user)
            for entity, rows in records.items():
                slug = entity.lower()
                listing = reverse(f"{slug}_list")
                self.assertEqual(list(self.client.get(listing).context["object_list"]),
                                 [rows[index]] if index is not None else [])
                for n, row in enumerate(rows):
                    detail = reverse(f"{slug}_detail", args=[row.pk])
                    self.assertEqual(self.client.get(detail).status_code, 200 if n == index else 404)
                    update = reverse(f"{slug}_update", args=[row.pk])
                    self.assertRedirects(self.client.post(update, {}), reverse("dashboard"))
                self.assertRedirects(self.client.post(reverse(f"{slug}_create"), {}), reverse("dashboard"))
            for entity in scope.get("hidden", []):
                self.assertRedirects(self.client.get(reverse(f"{entity.lower()}_list")), reverse("dashboard"))

        self.client.force_login(first)
        other = records[root][1]
        url = reverse(f"admin:core_{root.lower()}_change", args=[other.pk])
        self.client.post(url, {"appforge_account": first.pk})
        other.refresh_from_db()
        self.assertEqual(other.appforge_account_id, second.pk)
        query_field = scope["query_field"]
        searched = self.client.get(reverse(f"{root.lower()}_list"), {"q": getattr(other, query_field)})
        self.assertNotIn(other, list(searched.context["object_list"]))

        if "excluded_role" in scope:
            user = User.objects.create_user("excluded")
            Group.objects.get_or_create(name=scope["excluded_role"])[0].user_set.add(user)
            self.client.force_login(user)
            for entity, rows in records.items():
                self.assertRedirects(self.client.get(reverse(f"{entity.lower()}_detail", args=[rows[0].pk])),
                                     reverse("dashboard"))
