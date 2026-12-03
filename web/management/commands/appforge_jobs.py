"""Inspect and explicitly recover verified-abandoned jobs."""
from django.core.management.base import BaseCommand, CommandError
from web.jobs import mark_interrupted, retry_interrupted
from web.models import BackgroundJob


class Command(BaseCommand):
    help = 'Inspect jobs or recover a verified-abandoned execution.'

    def add_arguments(self, parser):
        parser.add_argument('operation', choices=['inspect', 'interrupt', 'retry'])
        parser.add_argument('job_id', type=int)
        parser.add_argument('--claim-token')
        parser.add_argument('--verified-stopped', action='store_true')
        parser.add_argument('--allow-uncertain-preparation', action='store_true')

    def handle(self, *args, **options):
        pk = options['job_id']
        try:
            if options['operation'] == 'interrupt':
                if not mark_interrupted(pk, options['claim_token'], verified_stopped=options['verified_stopped']):
                    raise CommandError('Claim changed or job is not running')
            elif options['operation'] == 'retry':
                if not retry_interrupted(pk, allow_uncertain_preparation=options['allow_uncertain_preparation']):
                    raise CommandError('Job cannot be retried: it changed or the work queue is full')
            job = BackgroundJob.objects.get(pk=pk)
            self.stdout.write(f'id={job.pk} operation={job.operation} status={job.status} attempts={job.attempts} '
                              f'claim={job.claim_token or "-"} heartbeat={job.heartbeat_at} lease={job.lease_until} '
                              f'draft={job.draft_id} revision={job.revision} error={job.error_code or "-"}')
        except (ValueError, BackgroundJob.DoesNotExist) as exc:
            raise CommandError(str(exc)) from exc
