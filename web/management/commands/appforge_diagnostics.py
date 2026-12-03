"""Summarize retained job measurements without emitting request data."""
import json
import math
from statistics import median

from django.core.management.base import BaseCommand
from web.models import JobMeasurement


class Command(BaseCommand):
    help = 'Aggregate retained job timings and reported usage.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=1000)

    def handle(self, *args, **options):
        limit = max(1, min(10000, options['limit']))
        records = list(JobMeasurement.objects.select_related('job').order_by('-recorded_at')[:limit])
        stages = ('queue_seconds', 'classifier_ner_seconds', 'routing_other_seconds', 'provider_seconds',
                  'validation_seconds', 'review_validation_seconds', 'render_seconds', 'migration_seconds', 'packaging_seconds', 'job_seconds')
        report = {'samples': len(records), 'small_sample': len(records) < 30,
                  'failures': sum(item.job.status == 'failed' for item in records),
                  'retried_jobs': sum(item.job.attempts > 1 for item in records),
                  'validation_retries_known': sum(item.values.get('validation_retry_count') or 0 for item in records),
                  'validation_retry_samples': sum(type(item.values.get('validation_retry_count')) is int for item in records),
                  'known_reported_tokens': sum(item.values.get('tokens') or 0 for item in records
                                               if type(item.values.get('tokens')) is int),
                  'token_complete_samples': sum(item.values.get('usage_complete') is True for item in records),
                  'token_samples': sum(type(item.values.get('tokens')) is int for item in records),
                  'stages': {}}
        for stage in stages:
            values = sorted(item.values[stage] for item in records
                            if type(item.values.get(stage)) in (int, float) and math.isfinite(item.values[stage]))
            if values:
                report['stages'][stage] = {'samples': len(values), 'small_sample': len(values) < 30,
                                           'median': median(values), 'p95': values[math.ceil(len(values) * .95) - 1]}
        self.stdout.write(json.dumps(report, sort_keys=True))
