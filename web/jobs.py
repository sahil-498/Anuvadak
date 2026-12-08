"""Fenced claims for trusted portal preparation/build jobs.

Lease expiry is a signal for investigation, never proof of process death.
"""
from __future__ import annotations

from datetime import timedelta
import uuid

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from web.models import BackgroundJob, QuotaReservation, SpecDraft


class AdmissionBusy(Exception):
    pass


def _lock_job_limits():
    """Serialize global queue and running-limit decisions within a transaction."""
    if connection.vendor == 'postgresql':
        if not connection.in_atomic_block:
            raise RuntimeError('Job limit lock requires an atomic transaction')
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s, %s)', [1095124551, 1])


def check_admission(owner_id):
    """Check under the caller's transaction, before reserving quota."""
    _lock_job_limits()
    active = BackgroundJob.objects.filter(status__in=['queued', 'running'])
    if (active.filter(owner_id=owner_id).count() >= max(0, getattr(settings, 'APPFORGE_MAX_ACCOUNT_JOBS', 3))
            or active.filter(status='queued').count() >= max(0, getattr(settings, 'APPFORGE_MAX_QUEUED_JOBS', 50))):
        raise AdmissionBusy


def claim_next(lease_seconds=60):
    """Claim one queued row with a compare-and-set; losers retry later."""
    if connection.vendor == 'postgresql':
        with transaction.atomic():
            _lock_job_limits()
            return _claim_next(lease_seconds)
    return _claim_next(lease_seconds)


def _claim_next(lease_seconds):
    pk = BackgroundJob.objects.filter(status='queued').order_by('created_at', 'pk').values_list('pk', flat=True).first()
    if pk is None:
        return None
    now = timezone.now()
    token = uuid.uuid4().hex
    table = connection.ops.quote_name(BackgroundJob._meta.db_table)
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {table} SET status='running', claim_token=%s, attempts=attempts+1, "
                       f"started_at=%s, heartbeat_at=%s, lease_until=%s, finished_at=NULL "
                       f"WHERE id=%s AND status='queued' AND "
                       f"(SELECT COUNT(*) FROM {table} WHERE status='running') < %s",
                       [token, now, now, now + timedelta(seconds=lease_seconds), pk,
                        max(0, getattr(settings, 'APPFORGE_MAX_RUNNING_JOBS', 2))])
        changed = cursor.rowcount
    return BackgroundJob.objects.get(pk=pk, claim_token=token) if changed else None


def heartbeat(pk, token, lease_seconds=60):
    now = timezone.now()
    return BackgroundJob.objects.filter(pk=pk, status='running', claim_token=token).update(
        heartbeat_at=now, lease_until=now + timedelta(seconds=lease_seconds)) == 1


def mark_interrupted(pk, expected_token, *, verified_stopped):
    if not verified_stopped or not expected_token:
        raise ValueError('Verify the worker has stopped and provide its claim token')
    now = timezone.now()
    return BackgroundJob.objects.filter(pk=pk, status='running', claim_token=expected_token).update(
        status='interrupted', claim_token='', finished_at=now, error_code='EXECUTION_INTERRUPTED') == 1


def retry_interrupted(pk, *, allow_uncertain_preparation=False):
    job = BackgroundJob.objects.get(pk=pk)
    if job.operation == 'prepare' and not allow_uncertain_preparation:
        raise ValueError('Preparation may have called a provider; explicit retry authorization is required')
    table = connection.ops.quote_name(BackgroundJob._meta.db_table)
    with transaction.atomic():
        _lock_job_limits()
        with connection.cursor() as cursor:
            cursor.execute(f"UPDATE {table} SET status='queued', heartbeat_at=NULL, lease_until=NULL, finished_at=NULL, error_code='' "
                       f"WHERE id=%s AND status='interrupted' AND claim_token='' "
                       f"AND (SELECT COUNT(*) FROM {table} WHERE status='queued') < %s "
                       f"AND (SELECT COUNT(*) FROM {table} WHERE owner_id=%s AND status IN ('queued','running')) < %s",
                       [pk, max(0, getattr(settings, 'APPFORGE_MAX_QUEUED_JOBS', 50)), job.owner_id,
                        max(0, getattr(settings, 'APPFORGE_MAX_ACCOUNT_JOBS', 3))])
            return cursor.rowcount == 1


def publish_preparation(pk, token, spec, source, usage, interpreted_prompt='', access_requirements=None):
    with transaction.atomic():
        job = BackgroundJob.objects.get(pk=pk)
        claimed = BackgroundJob.objects.filter(pk=pk, status='running', claim_token=token).update(
            status='succeeded', claim_token='', finished_at=timezone.now(), error_code='')
        if not claimed:
            return False
        changed = SpecDraft.objects.filter(pk=job.draft_id, owner_id=job.owner_id, revision=job.revision, state='preparing').update(
            spec=spec, source=source, usage=usage, interpreted_prompt=interpreted_prompt,
            access_requirements=access_requirements or [],
            interpretation_confirmed=False, state='ready', error_message='', updated_at=timezone.now())
        if not changed:
            raise ValueError('Draft changed before preparation publication')
        return True


def publish_failure(pk, token, code):
    """Fence failure and release preparation quota at most once in one transaction."""
    with transaction.atomic():
        job = BackgroundJob.objects.get(pk=pk)
        changed = BackgroundJob.objects.filter(pk=pk, status='running', claim_token=token).update(
            status='failed', claim_token='', finished_at=timezone.now(), error_code=code)
        if not changed:
            return False
        if job.operation == 'prepare':
            changed_draft = SpecDraft.objects.filter(pk=job.draft_id, owner_id=job.owner_id, state='preparing', revision=job.revision).update(
                state='preparation_failed', spec=None, error_message=code, updated_at=timezone.now())
            if changed_draft:
                QuotaReservation.objects.filter(draft_id=job.draft_id, owner_id=job.owner_id).delete()
        else:
            if job.result_id:
                from web.models import GenerationRequest
                GenerationRequest.objects.filter(pk=job.result_id, owner_id=job.owner_id, status='pending').update(status='failed', error_message=code)
            SpecDraft.objects.filter(pk=job.draft_id, owner_id=job.owner_id, state='building', revision=job.revision).update(
                state='failed', error_message=code, updated_at=timezone.now())
        return True


def publish_build(pk, token, spec, source, zip_path, pdf_path, *, evidence=None):
    from web.models import GenerationRequest
    with transaction.atomic():
        job = BackgroundJob.objects.select_related('draft').get(pk=pk)
        claimed = BackgroundJob.objects.filter(pk=pk, status='running', claim_token=token).update(
            status='succeeded', claim_token='', published_attempt=token, finished_at=timezone.now(), error_code='')
        if not claimed:
            return False
        draft = job.draft
        changed = SpecDraft.objects.filter(pk=draft.pk, owner_id=job.owner_id, revision=job.revision, state='building').update(
            state='built', error_message='', updated_at=timezone.now())
        if not changed:
            raise ValueError('Draft changed before build publication')
        if evidence:
            from web.models import RequirementEvidence
            for item in evidence['records']:
                RequirementEvidence.objects.create(draft_id=draft.pk, revision=job.revision,
                    input_hash=evidence['input_hash'], spec_hash=evidence['spec_hash'], **item)
        if job.result_id:
            changed_result = GenerationRequest.objects.filter(pk=job.result_id, owner_id=job.owner_id, draft=draft, status='pending').update(
                theme=spec.theme, source=source, app_name=spec.app_name, built_spec=spec.model_dump(mode='json'), zip_path=str(zip_path), pdf_path=str(pdf_path), status='completed', error_message='')
            if not changed_result:
                raise ValueError('Build record changed before publication')
        else:
            result = GenerationRequest.objects.create(owner_id=job.owner_id, draft=draft, draft_revision=job.revision,
                client_ip=draft.client_ip, prompt=draft.original_prompt, theme=spec.theme, source=source,
                app_name=spec.app_name, built_spec=spec.model_dump(mode='json'), zip_path=str(zip_path), pdf_path=str(pdf_path), status='completed')
            BackgroundJob.objects.filter(pk=pk, status='succeeded').update(result=result)
        from web.windows_runner import enqueue
        enqueue(job.result_id or result.pk, zip_path)
        return True
