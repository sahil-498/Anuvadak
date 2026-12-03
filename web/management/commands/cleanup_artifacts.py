"""Conservative cleanup of completed, token-named worker attempt directories."""
from datetime import timedelta
from pathlib import Path
import re
import shutil

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from web.artifacts import contained_path, is_link
from web.models import BackgroundJob, GenerationRequest

_ATTEMPT = re.compile(r'job-(\d+)-([a-f0-9]{32})\Z')


def unsafe_tree(path):
    return is_link(path) or any(is_link(item) for item in path.rglob('*'))


def eligible(directory, cutoff):
    match = _ATTEMPT.fullmatch(directory.name)
    if not match or not directory.is_dir() or unsafe_tree(directory):
        return False
    job = BackgroundJob.objects.filter(pk=int(match.group(1))).first()
    if job is None or job.status not in ('succeeded', 'failed') or not job.finished_at or job.finished_at > cutoff:
        return False
    # Unknown/legacy references are retained. Every known reference must be
    # backed by an old terminal build; an active or newer reference protects it.
    for record in GenerationRequest.objects.exclude(zip_path='', pdf_path='').iterator():
        paths = [Path(value) for value in (record.zip_path, record.pdf_path) if value]
        try:
            referenced = any(path.is_relative_to(directory) or path.resolve().is_relative_to(directory) for path in paths)
        except (OSError, RuntimeError):
            return False
        if not referenced:
            continue
        if record.pk != job.result_id:
            return False
        jobs = BackgroundJob.objects.filter(result_id=record.pk)
        if (not jobs.exists() or jobs.exclude(status__in=['succeeded', 'failed']).exists()
                or jobs.filter(finished_at__isnull=True).exists() or jobs.filter(finished_at__gt=cutoff).exists()):
            return False
    return True


class Command(BaseCommand):
    help = 'Inspect old worker attempts; delete only with --apply.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        root = Path(settings.MEDIA_ROOT)
        if any(is_link(path) for path in (root, *root.absolute().parents)):
            raise CommandError('Artifact root must not be a link.')
        if not root.exists():
            self.stdout.write('No artifact root; nothing to do.')
            return
        root = root.resolve()
        cutoff = timezone.now() - timedelta(days=max(1, getattr(settings, 'APPFORGE_ARTIFACT_RETENTION_DAYS', 30)))
        for directory in root.iterdir():
            if not eligible(directory, cutoff):
                continue
            if options['apply']:
                with transaction.atomic():
                    match = _ATTEMPT.fullmatch(directory.name)
                    BackgroundJob.objects.filter(pk=int(match.group(1))).update(attempts=F('attempts'))
                    if contained_path(root, directory) is None or directory.parent != root or not eligible(directory, cutoff):
                        continue
                    shutil.rmtree(directory)
            self.stdout.write(('removed ' if options['apply'] else 'would remove ') + directory.name)
