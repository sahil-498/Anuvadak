"""Expire content and snapshots without removing job or download history."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import shutil

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from scripts.sqlite_artifact_backup import BACKUP_MANIFEST
from web.artifacts import contained_path, is_link
from web.management.commands.cleanup_artifacts import unsafe_tree
from web.models import EmailSignupChallenge, GenerationRequest, SpecDraft, TerminalPending


ACTIVE = ("queued", "running", "interrupted")
CACHE_FILE = re.compile(r"[a-f0-9]{64}(?:\.previous-[a-f0-9]{16})?\.json\Z")
CANDIDATE_FILE = re.compile(r"[a-f0-9]{64}\.json\Z")


class Command(BaseCommand):
    help = "Preview expired portal data. Use --apply to remove eligible content."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--backup-root", type=Path, help="An absolute directory of managed SQLite snapshots")

    def handle(self, *args, **options):
        apply = options["apply"]
        now = timezone.now()
        cutoff = now - timedelta(days=max(1, settings.APPFORGE_DRAFT_RETENTION_DAYS))
        backup_root = options["backup_root"]
        if backup_root is not None:
            media_root = Path(settings.MEDIA_ROOT).resolve()
            if (not backup_root.is_absolute() or not backup_root.is_dir()
                    or any(is_link(path) for path in (backup_root, *backup_root.parents))):
                raise CommandError("Backup root must be an absolute, link-free directory")
            backup_root = backup_root.resolve()
            if backup_root.is_relative_to(media_root) or media_root.is_relative_to(backup_root):
                raise CommandError("Backup root must be separate from the live artifact root")

        drafts = SpecDraft.objects.filter(updated_at__lt=cutoff).exclude(
            state__in=["preparing", "building", "expired"],
        ).exclude(background_jobs__status__in=ACTIVE)
        builds = GenerationRequest.objects.filter(
            created_at__lt=cutoff, status__in=["completed", "failed"],
        ).filter(~Q(prompt="") | Q(built_spec__isnull=False)).exclude(
            background_jobs__status__in=ACTIVE,
        ).exclude(background_jobs__finished_at__gte=cutoff).exclude(draft__background_jobs__status__in=ACTIVE)
        for label, rows, fields in (
            ("draft contents", drafts, {"state": "expired", "original_prompt": "", "interpreted_prompt": "",
                                        "spec": None, "requirement_decisions": {}}),
            ("build contents", builds, {"prompt": "", "built_spec": None}),
        ):
            count = rows.update(**fields) if apply else rows.count()
            self.stdout.write(f"{'expired' if apply else 'would expire'} {count} {label}")

        # Leave a grace period for expired signup challenges that can be resent.
        for label, rows in (
            ("signup challenges", EmailSignupChallenge.objects.filter(expires_at__lt=now - timedelta(days=1))),
            ("pending terminal queries", TerminalPending.objects.filter(expires_at__lt=now)),
        ):
            count = rows.delete()[0] if apply else rows.count()
            self.stdout.write(f"{'removed' if apply else 'would remove'} {count} {label}")

        file_cutoff = (now - timedelta(days=max(1, settings.APPFORGE_SPEC_FILE_RETENTION_DAYS))).timestamp()
        for root, pattern in ((Path(settings.BASE_DIR) / ".cache/specs", CACHE_FILE),
                              (Path(settings.BASE_DIR) / "blueprints/candidates", CANDIDATE_FILE)):
            if not root.is_dir():
                continue
            for item in root.iterdir():
                if not pattern.fullmatch(item.name) or contained_path(root, item.absolute()) is None:
                    continue
                try:
                    if not item.is_file() or item.stat().st_mtime >= file_cutoff:
                        continue
                    if apply:
                        item.unlink(missing_ok=True)
                except FileNotFoundError:
                    continue
                self.stdout.write(f"{'removed' if apply else 'would remove'} {root.name}/{item.name}")

        if backup_root is not None:
            cutoff = now - timedelta(days=max(1, settings.APPFORGE_BACKUP_RETENTION_DAYS))
            for directory in backup_root.iterdir():
                if contained_path(backup_root, directory) is None or not directory.is_dir():
                    continue
                marker = directory / BACKUP_MANIFEST
                if not marker.is_file() or is_link(marker):
                    continue
                try:
                    manifest = json.loads(marker.read_text(encoding="utf-8"))
                    created_at = datetime.fromisoformat(manifest["created_at"])
                    if (manifest.get("format") != 1 or created_at.tzinfo is None or created_at >= cutoff
                            or {entry.name for entry in directory.iterdir()} != {BACKUP_MANIFEST, "portal.sqlite3", "artifacts"}
                            or not (directory / "portal.sqlite3").is_file()
                            or not (directory / "artifacts").is_dir() or unsafe_tree(directory)):
                        continue
                except (OSError, TypeError, KeyError, ValueError, AttributeError):
                    continue
                if apply and contained_path(backup_root, directory) == directory:
                    shutil.rmtree(directory)
                self.stdout.write(f"{'removed' if apply else 'would remove'} backup {directory.name}")
