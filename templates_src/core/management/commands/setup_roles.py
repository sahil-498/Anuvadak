"""
management/commands/setup_roles.py
===================================
Creates Django Groups for each role in the registry, assigns the correct
model-level permissions, and creates a default superuser from env vars.

Usage:
    python manage.py setup_roles

Environment variables used:
    ADMIN_USERNAME and ADMIN_PASSWORD (optional; both required to create an admin)
"""
import os

from django.contrib.auth.models import Group, Permission, User
from django.contrib.auth.password_validation import validate_password
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.registry import CRUD_TO_DJANGO, ENTITY_REGISTRY, ROLE_LIST
from core import models as m


class Command(BaseCommand):
    help = "Create Groups with permissions and a default admin user."

    @transaction.atomic
    def handle(self, *args, **options):
        self._create_groups()
        self._create_admin()

    # ------------------------------------------------------------------

    def _create_groups(self):
        for role in ROLE_LIST:
            group, created = Group.objects.get_or_create(name=role)
            action = "Created" if created else "Updated"
            self.stdout.write(f"  {action} group: {role}")

            # Clear existing permissions so re-runs are idempotent
            group.permissions.clear()

            for entity in ENTITY_REGISTRY:
                crud_string = entity.permissions.get(role, "")
                if not crud_string:
                    continue

                model_cls = getattr(m, entity.name)
                ct = ContentType.objects.get_for_model(model_cls)

                for letter, django_action in CRUD_TO_DJANGO.items():
                    if letter in crud_string:
                        codename = f"{django_action}_{entity.model_name}"
                        try:
                            perm = Permission.objects.get(
                                codename=codename, content_type=ct
                            )
                            group.permissions.add(perm)
                            self.stdout.write(
                                f"    + {role}: {codename}", ending="\n"
                            )
                        except Permission.DoesNotExist:
                            self.stderr.write(
                                f"    ! Permission not found: {codename}"
                            )

        self.stdout.write(self.style.SUCCESS("Groups and permissions set up."))

    # ------------------------------------------------------------------

    def _create_admin(self):
        username = os.environ.get("ADMIN_USERNAME", "").strip()
        password = os.environ.get("ADMIN_PASSWORD", "")
        if not username or not password:
            self.stdout.write("Admin credentials not configured; use createsuperuser to create an admin.")
            return

        if User.objects.filter(username=username).exists():
            self.stdout.write(f"Superuser '{username}' already exists — skipping.")
            return

        try:
            validate_password(password, User(username=username))
        except ValidationError as exc:
            raise CommandError("ADMIN_PASSWORD failed validation. " + " ".join(exc.messages)) from None
        User.objects.create_superuser(username=username, password=password)
        self.stdout.write(
            self.style.SUCCESS(f"Superuser '{username}' created.")
        )
