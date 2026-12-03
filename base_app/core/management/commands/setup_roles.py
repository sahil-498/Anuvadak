"""
management/commands/setup_roles.py
===================================
Creates Django Groups for each role in the registry, assigns the correct
model-level permissions, and creates a default superuser from env vars.

Usage:
    python manage.py setup_roles

Environment variables used:
    ADMIN_USERNAME  (default: "admin")
    ADMIN_PASSWORD  (default: "changeme123")
"""
import os

from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand

from core.registry import CRUD_TO_DJANGO, ENTITY_REGISTRY, ROLE_LIST
from core import models as m


class Command(BaseCommand):
    help = "Create Groups with permissions and a default admin user."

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
        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD", "changeme123")

        if User.objects.filter(username=username).exists():
            self.stdout.write(f"Superuser '{username}' already exists — skipping.")
            return

        User.objects.create_superuser(username=username, password=password)
        self.stdout.write(
            self.style.SUCCESS(f"Superuser '{username}' created.")
        )
