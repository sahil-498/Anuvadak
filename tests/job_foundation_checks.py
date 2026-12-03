"""Run queue integration checks in a disposable, file-backed Django database."""
import os
from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.conf import settings
root = Path(sys.argv[1]).resolve()
settings.configure(
    SECRET_KEY='job-test-only', USE_TZ=True, TIME_ZONE='UTC',
    DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': root / 'jobs.sqlite3', 'OPTIONS': {'timeout': 20}}},
    INSTALLED_APPS=['django.contrib.auth', 'django.contrib.contenttypes', 'web'],
    DEFAULT_AUTO_FIELD='django.db.models.BigAutoField',
)
import django
django.setup()
from django.core.management import call_command
from django.db import close_old_connections, connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from web.models import BackgroundJob, QuotaReservation, SpecDraft
from web.jobs import claim_next, heartbeat, mark_interrupted, publish_failure, publish_preparation, retry_interrupted
from django.contrib.auth import get_user_model

executor = MigrationExecutor(connection)
executor.migrate([('web', '0005_terminal_access')])
old = executor.loader.project_state([('web', '0005_terminal_access')]).apps
OldUser, OldDraft = old.get_model('auth', 'User'), old.get_model('web', 'SpecDraft')
legacy_user = OldUser.objects.create(username='legacy')
legacy = OldDraft.objects.create(owner_id=legacy_user.pk, original_prompt='legacy draft', selected_theme='midnight', client_ip='test', state='ready')
executor = MigrationExecutor(connection)
executor.migrate(executor.loader.graph.leaf_nodes())
assert SpecDraft.objects.get(pk=legacy.pk).original_prompt == 'legacy draft'
call_command('makemigrations', 'web', check=True, dry_run=True, verbosity=0)
user = get_user_model().objects.create_user(username='owner')
draft = SpecDraft.objects.create(owner=user, original_prompt='library', selected_theme='midnight', client_ip='test')
QuotaReservation.objects.create(owner=user, draft=draft, quota_date=timezone.localdate(), slot=1)
job = BackgroundJob.objects.create(owner=user, draft=draft, operation='prepare', revision=draft.revision)
barrier = Barrier(2)
def competing_claim():
    close_old_connections()
    barrier.wait(timeout=10)
    try:
        claimed = claim_next()
        return claimed.claim_token if claimed else None
    finally:
        close_old_connections()
with ThreadPoolExecutor(max_workers=2) as pool:
    tokens = list(pool.map(lambda _: competing_claim(), range(2)))
tokens = [token for token in tokens if token]
assert len(tokens) == 1, tokens
token = tokens[0]
assert heartbeat(job.pk, token)
assert not mark_interrupted(job.pk, 'incorrect', verified_stopped=True)
try:
    mark_interrupted(job.pk, token, verified_stopped=False)
    raise AssertionError('verification must be required')
except ValueError:
    pass
assert mark_interrupted(job.pk, token, verified_stopped=True)
assert not heartbeat(job.pk, token)
assert not publish_preparation(job.pk, token, {'anything': 'old'}, 'old', {})
assert not publish_failure(job.pk, token, 'STALE')
assert QuotaReservation.objects.filter(draft=draft).exists()
try:
    retry_interrupted(job.pk)
    raise AssertionError('uncertain provider retry must require authorization')
except ValueError:
    pass
assert retry_interrupted(job.pk, allow_uncertain_preparation=True)
new = claim_next()
assert new and new.claim_token != token and new.attempts == 2
assert publish_failure(job.pk, new.claim_token, 'SPEC_GENERATION_FAILED')
assert not QuotaReservation.objects.filter(draft=draft).exists()
assert not publish_failure(job.pk, new.claim_token, 'SPEC_GENERATION_FAILED')
job.refresh_from_db()
draft.refresh_from_db()
assert job.status == 'failed' and draft.state == 'preparation_failed'
print('file-backed claims, fencing, quota release, retry and legacy migration passed')

# Run real worker code with a deterministic provider and trusted generator/packager.
from web.job_worker import run_claimed
import json
sample = json.loads((Path(__file__).resolve().parent.parent / 'examples' / 'library.json').read_text(encoding='utf-8'))
other = SpecDraft.objects.create(owner=user, original_prompt='library records', selected_theme=sample['theme'], client_ip='test')
QuotaReservation.objects.create(owner=user, draft=other, quota_date=timezone.localdate(), slot=2)
preparation = BackgroundJob.objects.create(owner=user, draft=other, operation='prepare', revision=other.revision)
prep_claim = claim_next()
assert prep_claim.pk == preparation.pk
calls = []
def fake_provider(*, prompt, theme):
    calls.append((prompt, theme))
    return sample, {'source': 'blueprint', 'total_tokens': 0, 'latency': 0.0}
assert run_claimed(prep_claim, provider=fake_provider, output_root=root / 'output')
other.refresh_from_db()
assert other.state == 'ready' and len(calls) == 1 and QuotaReservation.objects.filter(draft=other).exists()
other.state = 'building'
other.save(update_fields=['state'])
build = BackgroundJob.objects.create(owner=user, draft=other, operation='build', revision=other.revision)
build_claim = claim_next()
assert build_claim.pk == build.pk
assert run_claimed(build_claim, output_root=root / 'output')
build.refresh_from_db()
other.refresh_from_db()
assert build.status == 'succeeded' and other.state == 'built'
assert Path(build.result.zip_path).is_file() and Path(build.result.pdf_path).is_file()
assert Path(build.result.zip_path).resolve().is_relative_to((root / 'output').resolve())
assert QuotaReservation.objects.filter(draft=other).exists()
print('fake preparation and real generated-package worker execution passed')

# Invalidate a live claim while its fake provider is in flight; late results are fenced.
from threading import Event, Thread
third = SpecDraft.objects.create(owner=user, original_prompt='uncertain preparation', selected_theme='midnight', client_ip='test')
QuotaReservation.objects.create(owner=user, draft=third, quota_date=timezone.localdate(), slot=3)
uncertain = BackgroundJob.objects.create(owner=user, draft=third, operation='prepare', revision=third.revision)
old_claim = claim_next()
started, release = Event(), Event()
worker_result = []
def slow_provider(*, prompt, theme):
    started.set()
    assert release.wait(10)
    return sample, {'source': 'blueprint', 'total_tokens': 0}
def run_stale():
    close_old_connections()
    try:
        worker_result.append(run_claimed(old_claim, provider=slow_provider, output_root=root / 'output'))
    finally:
        close_old_connections()
thread = Thread(target=run_stale)
thread.start()
assert started.wait(10)
assert heartbeat(uncertain.pk, old_claim.claim_token)
assert mark_interrupted(uncertain.pk, old_claim.claim_token, verified_stopped=True)
release.set()
thread.join(20)
assert not thread.is_alive() and worker_result == [False]
third.refresh_from_db()
uncertain.refresh_from_db()
assert third.state == 'preparing' and third.spec is None and uncertain.status == 'interrupted'
assert QuotaReservation.objects.filter(draft=third).exists()
assert retry_interrupted(uncertain.pk, allow_uncertain_preparation=True)
retry_claim = claim_next()
assert retry_claim.claim_token != old_claim.claim_token
assert run_claimed(retry_claim, provider=fake_provider, output_root=root / 'output')
third.refresh_from_db()
assert third.state == 'ready'
print('stale in-flight preparation was fenced; explicit retry preserved reservation')

# A build invalidated after packaging must not attach its old attempt artifacts.
import web.job_worker as worker_module
from web.jobs import publish_build
third.state = 'building'
third.save(update_fields=['state'])
interrupted_build = BackgroundJob.objects.create(owner=user, draft=third, operation='build', revision=third.revision)
old_build = claim_next()
old_package = worker_module.build_package
old_files = []
def invalidate_after_package(*args, **kwargs):
    files = old_package(*args, **kwargs)
    old_files.append(files)
    assert mark_interrupted(old_build.pk, old_build.claim_token, verified_stopped=True)
    return files
worker_module.build_package = invalidate_after_package
try:
    assert not run_claimed(old_build, output_root=root / 'output')
finally:
    worker_module.build_package = old_package
interrupted_build.refresh_from_db()
third.refresh_from_db()
assert interrupted_build.status == 'interrupted' and interrupted_build.result_id is None
assert third.state == 'building' and QuotaReservation.objects.filter(draft=third).exists()
assert retry_interrupted(interrupted_build.pk)
fresh_build = claim_next()
assert fresh_build.claim_token != old_build.claim_token
assert run_claimed(fresh_build, output_root=root / 'output')
fresh_build.refresh_from_db()
assert Path(fresh_build.result.zip_path) != Path(old_files[0]['zip_path'])
assert not Path(old_files[0]['zip_path']).exists()  # only the invalidated attempt was cleaned
assert Path(fresh_build.result.zip_path).exists()
print('stale build output remained isolated; retry attached only its fresh package')

# A pre-existing claim directory is not owned by this execution and is untouched.
collision_draft = SpecDraft.objects.create(owner=user, original_prompt='collision', selected_theme='midnight', client_ip='test', state='building', spec=sample)
collision = BackgroundJob.objects.create(owner=user, draft=collision_draft, operation='build', revision=collision_draft.revision)
collision_claim = claim_next()
preexisting = root / 'output' / f'job-{collision_claim.pk}-{collision_claim.claim_token}'
preexisting.mkdir()
(preexisting / 'sentinel').write_text('preserve', encoding='utf-8')
assert not run_claimed(collision_claim, output_root=root / 'output')
assert (preexisting / 'sentinel').read_text(encoding='utf-8') == 'preserve'

# Distinct queued jobs still cannot exceed the shared running limit.
settings.APPFORGE_MAX_RUNNING_JOBS = 1
for number in range(2):
    item = SpecDraft.objects.create(owner=user, original_prompt=f'limit {number}', selected_theme='midnight', client_ip='test')
    BackgroundJob.objects.create(owner=user, draft=item, operation='prepare', revision=item.revision)
barrier = Barrier(2)
with ThreadPoolExecutor(max_workers=2) as pool:
    claims = list(pool.map(lambda _: competing_claim(), range(2)))
assert len([value for value in claims if value]) == 1
assert BackgroundJob.objects.filter(status='running').count() == 1
assert BackgroundJob.objects.filter(status='queued').count() == 1
assert claim_next() is None
print('concurrent workers respected the running limit')
