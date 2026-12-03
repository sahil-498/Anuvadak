"""Execute trusted jobs outside request handlers with claim-token fencing."""
from __future__ import annotations

from contextlib import contextmanager
import logging
import shutil
from pathlib import Path
import threading
import time
from datetime import timedelta

from django.db import close_old_connections
from django.conf import settings

from generator.generate import generate_project
from generator.package import build_package
from generator.spec_schema import AppSpec
from generator.llm import SpecError
from generator.db_design import DesignError
from pydantic import ValidationError
from web.jobs import heartbeat, publish_build, publish_failure, publish_preparation
from web.models import SpecDraft
from web.spec_review import validate_reviewed_spec
from generator.prompt_language import InterpretationError, normalize_prompt
from generator.timing import collect_timings, timed
from generator.access_requirements import AccessRequirementError, requirements_for_request
from web.requirements import (RequirementResolutionError, blocks_build, draft_access_requirements,
                              draft_requirements)

log = logging.getLogger('web.jobs')


def worker_heartbeat(worker_id):
    if not worker_id:
        return
    try:
        from django.utils import timezone
        from web.models import WorkerHeartbeat
        now = timezone.now()
        WorkerHeartbeat.objects.update_or_create(worker_id=worker_id, defaults={'seen_at': now})
        WorkerHeartbeat.objects.filter(seen_at__lt=now - timedelta(days=1)).delete()
    except Exception:
        log.warning('WORKER_HEARTBEAT_FAILED')


@contextmanager
def renew_claim(job, interval=10, worker_id=None):
    stop = threading.Event()
    def renew():
        close_old_connections()
        try:
            while not stop.wait(interval):
                try:
                    if not heartbeat(job.pk, job.claim_token):
                        return
                    worker_heartbeat(worker_id)
                except Exception:
                    log.error('JOB_HEARTBEAT_FAILED')
        finally:
            close_old_connections()
    thread = threading.Thread(target=renew, name='appforge-job-heartbeat', daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=interval + 2)


def run_claimed(job, *, provider=None, output_root=None, worker_id=None):
    """Run a claim and record best-effort timings only after fenced completion."""
    started = time.perf_counter()
    with collect_timings() as timings:
        try:
            return _run_claimed(job, provider=provider, output_root=output_root, worker_id=worker_id)
        finally:
            try:
                from django.utils import timezone
                from web.models import BackgroundJob, JobMeasurement
                current = BackgroundJob.objects.select_related('draft').get(pk=job.pk)
                if current.attempts == job.attempts and current.status in {'succeeded', 'failed'}:
                    values = {key: round(value, 6) for key, value in timings.items()}
                    values['job_seconds'] = round(min(86400, time.perf_counter() - started), 6)
                    values['queue_seconds'] = max(0, (job.started_at - job.created_at).total_seconds())
                    if 'preparation_seconds' in values:
                        values['routing_other_seconds'] = round(max(0, values['preparation_seconds'] - sum(
                            values.get(key, 0) for key in ('classifier_ner_seconds', 'provider_seconds', 'validation_seconds'))), 6)
                    if 'render_and_migration_seconds' in values:
                        values['render_seconds'] = round(max(0, values['render_and_migration_seconds'] - values.get('migration_seconds', 0)), 6)
                    if job.operation == 'prepare' and current.status == 'succeeded':
                        usage = current.draft.usage
                        values.update({key: usage.get(key) for key in ('tokens', 'usage_complete', 'token_accounting')})
                        if usage.get('validation_retry_count') is not None:
                            values['validation_retry_count'] = usage['validation_retry_count']
                    now = timezone.now()
                    JobMeasurement.objects.update_or_create(job_id=job.pk, defaults={'recorded_at': now, 'values': values})
                    retention = max(1, min(365, getattr(settings, 'APPFORGE_METRICS_RETENTION_DAYS', 30)))
                    JobMeasurement.objects.filter(recorded_at__lt=now - timedelta(days=retention)).delete()
                    cutoff = list(JobMeasurement.objects.order_by('-recorded_at', '-pk').values_list('pk', flat=True)[10000:10100])
                    if cutoff:
                        JobMeasurement.objects.filter(pk__in=cutoff).delete()
            except Exception:
                log.warning('JOB_MEASUREMENT_FAILED')


def _run_claimed(job, *, provider=None, output_root=None, worker_id=None):
    """Run one already-claimed job; stale workers can never publish results."""
    attempt = project = None
    published = False
    try:
        with renew_claim(job, worker_id=worker_id):
            draft = SpecDraft.objects.get(pk=job.draft_id, owner_id=job.owner_id, revision=job.revision)
            if not heartbeat(job.pk, job.claim_token):
                return False
            if job.operation == 'prepare':
                if draft.state != 'preparing':
                    raise ValueError('Draft is not awaiting preparation')
                if provider is None:
                    from generator.llm import generate_spec
                    provider = generate_spec
                interpreted = ''
                interpretation_started = time.perf_counter()
                if draft.prompt_locale != 'en':
                    if getattr(settings, 'APPFORGE_PROMPT_NORMALIZATION', 'disabled') != 'provider':
                        raise InterpretationError('Interpretation is not configured')
                    interpreted = normalize_prompt(draft.original_prompt, draft.prompt_locale)
                spec, info = provider(prompt=interpreted if draft.prompt_locale != 'en' else draft.original_prompt.strip(), theme=draft.selected_theme)
                required = draft_access_requirements(draft)
                if not isinstance(required, list) or not isinstance(info.get('access_requirements', []), list):
                    raise AccessRequirementError('Access requirements are invalid; prepare this draft again.')
                required = list(dict.fromkeys(required + requirements_for_request(interpreted) + info.get('access_requirements', [])))
                spec = timed('review_validation_seconds')(validate_reviewed_spec)(spec.model_dump() if isinstance(spec, AppSpec) else spec, required)
                from web.views import _usage_payload
                retries = info.get('validation_retry_count')
                usage = {**_usage_payload(info), 'latency': round(info.get('latency', 0.0), 2),
                         'validation_retry_count': retries if type(retries) is int and 0 <= retries <= 2 else None}
                if interpreted:
                    # Interpretation calls are not included in spec-provider usage.
                    usage['token_accounting'] = 'partial' if (usage.get('tokens') or 0) > 0 else 'unknown'
                    usage['tokens'] = usage.get('tokens') or None
                    usage['usage_complete'] = False
                    usage['latency'] = round(time.perf_counter() - interpretation_started, 2)
                return publish_preparation(job.pk, job.claim_token, spec.model_dump(mode='json'), info.get('source', ''), usage, interpreted_prompt=interpreted, access_requirements=required)
            if job.operation == 'build':
                if draft.state != 'building':
                    raise ValueError('Draft is not awaiting a build')
                if draft.prompt_locale != 'en' and (not draft.interpreted_prompt or not draft.interpretation_confirmed):
                    raise InterpretationError('Interpretation review is required')
                required = draft_access_requirements(draft)
                spec = timed('review_validation_seconds')(validate_reviewed_spec)(draft.spec, required)
                rows = draft_requirements(draft)
                if blocks_build(rows):
                    raise RequirementResolutionError('Resolve the saved requirements before building.')
                root = Path(output_root) if output_root is not None else Path(settings.MEDIA_ROOT)
                root.mkdir(parents=True, exist_ok=True)
                attempt_path = root / f'job-{job.pk}-{job.claim_token}'
                attempt_path.mkdir(exist_ok=False)
                attempt = attempt_path
                from web.requirement_evidence import candidates, execute, input_hash, spec_hash
                evidence_input = input_hash(draft, spec)
                project = generate_project(spec, attempt / spec.app_name, base_dir=attempt,
                                           **({'access_requirements': required} if required else {}))
                checks = execute(project, candidates(rows, spec))
                evidence = {'records': checks, 'input_hash': evidence_input,
                            'spec_hash': spec_hash(spec)} if checks and input_hash(draft, spec) == evidence_input else None
                files = build_package(spec, project, attempt / 'package')
                from web.windows_package import build_windows, write_status
                from web.models import BackgroundJob
                BackgroundJob.objects.filter(pk=job.pk, status='running', claim_token=job.claim_token).update(error_code='WINDOWS_PACKAGING')
                windows_state = build_windows(project, attempt / 'package')
                try:
                    write_status(attempt / 'package', windows_state)
                except OSError:
                    log.warning('WINDOWS_STATUS_UNAVAILABLE')
                published = publish_build(job.pk, job.claim_token, spec, draft.source, files['zip_path'], files['pdf_path'],
                                          **({'evidence': evidence} if evidence else {}))
                return published
            raise ValueError('Unsupported job operation')
    except Exception as exc:
        log.error('BACKGROUND_JOB_FAILED')
        if job.operation == 'prepare' and isinstance(exc, InterpretationError):
            code = 'INTERPRETATION_FAILED'
        elif job.operation == 'prepare' and isinstance(exc, SpecError) and exc.public_code:
            code = exc.public_code
        elif isinstance(exc, RequirementResolutionError):
            code = 'REQUIREMENTS_UNRESOLVED'
        elif isinstance(exc, AccessRequirementError):
            code = 'PATIENT_ACCESS_REQUIRED'
        elif isinstance(exc, (ValidationError, DesignError)):
            code = 'INVALID_DATABASE_DESIGN' if job.operation == 'prepare' else 'INVALID_SAVED_SPEC'
        else:
            code = 'SPEC_GENERATION_FAILED' if job.operation == 'prepare' else 'PROJECT_BUILD_FAILED'
        publish_failure(job.pk, job.claim_token, code)
        return False
    finally:
        # Each attempt is exclusively named by its claim token. Never remove
        # files belonging to another claim, including a concurrent retry.
        target = project if published else attempt
        if target is not None:
            shutil.rmtree(target, ignore_errors=True)
