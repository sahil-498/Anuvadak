"""Run the AppForge background worker as a separate long-lived process."""
import time
import uuid
from pathlib import Path
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from web.jobs import claim_next
from web.job_worker import run_claimed


class Command(BaseCommand):
    help = 'Process trusted preparation/build jobs; run as a separate worker process.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')
        parser.add_argument('--poll-seconds', type=float, default=2.0)
        parser.add_argument('--stop-file', help='Stop between jobs when this file exists.')

    def handle(self, *args, **options):
        delay = max(0.1, min(options['poll_seconds'], 60.0))
        worker_id = uuid.uuid4().hex
        stop_file = Path(options['stop_file']) if options.get('stop_file') else None
        while True:
            if stop_file and stop_file.exists():
                return
            close_old_connections()
            from web.job_worker import worker_heartbeat
            worker_heartbeat(worker_id)
            job = claim_next()
            if job is not None:
                run_claimed(job, worker_id=worker_id)
            if options['once']:
                return
            if job is None:
                time.sleep(delay)
