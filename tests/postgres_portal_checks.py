"""Opt-in destructive checks ONLY against an empty, disposable PostgreSQL schema.

Run in a fresh process with test-only APPFORGE_POSTGRES_* settings and
APPFORGE_TEST_POSTGRES_CONFIRM=disposable. Never point this at live data.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch


def main():
    if (os.environ.get('APPFORGE_TEST_POSTGRES_CONFIRM') != 'disposable'
            or not os.environ.get('APPFORGE_POSTGRES_DB', '').startswith('test_appforge_')
            or not os.environ.get('APPFORGE_POSTGRES_SCHEMA', '').startswith('test_appforge_')):
        raise SystemExit('Refusing: use a designated disposable database and schema with test_appforge_ prefixes and explicit test confirmation.')
    with TemporaryDirectory(prefix='appforge-postgres-test-') as temp:
        os.environ['APPFORGE_ARTIFACT_ROOT'] = temp
        os.environ['DJANGO_SETTINGS_MODULE'] = 'web.settings_common'
        with patch('dotenv.load_dotenv', side_effect=AssertionError('dotenv is forbidden in tests')):
            import django
            django.setup()
        from django.conf import settings
        from django.contrib.auth import get_user_model
        from django.core.management import call_command
        from django.db import close_old_connections, connection, transaction
        from django.test import Client
        from django.utils import timezone
        from web.jobs import AdmissionBusy, check_admission, claim_next, mark_interrupted, retry_interrupted
        from web.models import BackgroundJob, GenerationRequest, QuotaReservation, SpecDraft
        from web.quota import reserve

        if connection.vendor != 'postgresql' or connection.introspection.table_names():
            raise SystemExit('Refusing: the configured PostgreSQL schema must be empty.')
        call_command('migrate', verbosity=0, interactive=False)
        if 'web_backgroundjob' not in connection.introspection.table_names():
            raise AssertionError('Django migration did not create the job table')
        settings.ALLOWED_HOSTS = ['testserver']
        user = get_user_model().objects.create_user(username='disposable_owner', password='not-a-real-password')
        other = get_user_model().objects.create_user(username='disposable_other', password='not-a-real-password')
        draft = SpecDraft.objects.create(owner=user, original_prompt='test', selected_theme='midnight', client_ip='127.0.0.1', state='built', spec={'app_name': 'TestApp'})
        artifact = Path(temp) / 'example.zip'
        artifact.write_bytes(b'fake-test-artifact')
        result = GenerationRequest.objects.create(owner=user, draft=draft, prompt='test', theme='midnight', client_ip='127.0.0.1', status='completed', zip_path=str(artifact))
        client = Client()
        client.force_login(user)
        assert client.get('/history/').status_code == 200
        response = client.get(f'/download/{result.pk}/zip/')
        assert response.status_code == 200 and b''.join(response.streaming_content) == b'fake-test-artifact'
        client.force_login(other)
        assert client.get(f'/download/{result.pk}/zip/').status_code == 404
        assert client.get(f'/drafts/{draft.pk}/').status_code == 404

        settings.APPFORGE_DAILY_GENERATION_LIMIT = 1
        drafts = [SpecDraft.objects.create(owner=user, original_prompt='quota', selected_theme='midnight', client_ip='127.0.0.1') for _ in range(2)]
        barrier = Barrier(2)
        def reserve_one(item):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return reserve(item)
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(reserve_one, drafts)) == [False, True]
        assert QuotaReservation.objects.filter(owner=user).count() == 1

        settings.APPFORGE_MAX_QUEUED_JOBS = 1
        settings.APPFORGE_MAX_ACCOUNT_JOBS = 3
        barrier = Barrier(2)
        def enqueue(item):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    with transaction.atomic():
                        check_admission(user.pk)
                        BackgroundJob.objects.create(owner=user, draft=item, operation='prepare', revision=item.revision)
                    return True
                except AdmissionBusy:
                    return False
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(enqueue, drafts)) == [False, True]

        queued_draft = SpecDraft.objects.create(owner=other, original_prompt='claim', selected_theme='midnight', client_ip='127.0.0.1')
        BackgroundJob.objects.create(owner=other, draft=queued_draft, operation='prepare', revision=1)
        settings.APPFORGE_MAX_RUNNING_JOBS = 1
        barrier = Barrier(2)
        def claim(_):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                job = claim_next()
                return job.pk if job else None
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            claimed = list(pool.map(claim, range(2)))
        assert len([item for item in claimed if item is not None]) == 1
        job = BackgroundJob.objects.get(pk=next(item for item in claimed if item is not None))
        assert not mark_interrupted(job.pk, 'wrong-token', verified_stopped=True)
        assert mark_interrupted(job.pk, job.claim_token, verified_stopped=True)
        try:
            retry_interrupted(job.pk)
        except ValueError:
            pass
        else:
            raise AssertionError('Uncertain preparation was retried without authorization')
        settings.APPFORGE_MAX_QUEUED_JOBS = 3
        assert retry_interrupted(job.pk, allow_uncertain_preparation=True)
        assert BackgroundJob.objects.get(pk=job.pk).status == 'queued'
        print('Disposable PostgreSQL migration, ownership, quota, admission, claim and recovery checks passed.')


if __name__ == '__main__':
    main()
