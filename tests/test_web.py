"""
tests/test_web.py
-----------------
Tests for AppForge Web application:
- Landing page (/) rendering and theme options
- Theme preview API endpoint
- Generator view validation (empty prompt, invalid theme)
- Successful generation and ZIP/PDF packaging delivery
- Artifact download endpoints (/download/<id>/zip/ and /download/<id>/pdf/)
- Per-IP daily rate limit enforcement (429 on 6th request)
- Terminal.SQL assistant route (/sql/)
"""

from __future__ import annotations

import importlib
import json
import pathlib
import socket
from types import SimpleNamespace
from unittest.mock import Mock, patch

import django
import pytest
from django.conf import settings
from django.core.management import call_command
from django.db import connections, transaction
from django.test import Client
from generator.llm import generate_spec as _real_generate_spec


_ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_worker_stop_file_finishes_current_job_and_does_not_claim_another(web_runtime, tmp_path):
    from web.management.commands.run_appforge_worker import Command

    marker = tmp_path / 'stop'
    job = object()
    def finish_job(*args, **kwargs):
        marker.touch()
    with patch('web.management.commands.run_appforge_worker.close_old_connections'), \
         patch('web.job_worker.worker_heartbeat'), \
         patch('web.management.commands.run_appforge_worker.claim_next', return_value=job) as claim, \
         patch('web.management.commands.run_appforge_worker.run_claimed', side_effect=finish_job) as run:
        Command().handle(poll_seconds=0.1, once=False, stop_file=str(marker))
    claim.assert_called_once_with()
    run.assert_called_once()


def test_portal_migrations_match_models(web_runtime):
    call_command('makemigrations', 'web', check=True, dry_run=True, verbosity=0)


@pytest.mark.parametrize('locale,prompt', [
    ('en', '  Create a library catalog.  '),
    ('hi', '  पुस्तकालय Book के लिए १० प्रतियां  '),
    ('mr', 'ग्रंथालयात Book च्या १० प्रती'),
    ('gu', 'લાઇબ્રેરીમાં Book ની ૧૦ નકલો'),
    ('ta', 'நூலகத்தில் Book ௧௦ பிரதிகள்'),
    ('te', 'లైబ్రరీలో Book ౧౦ ప్రతులు'),
])
def test_prompt_language_preserves_input_and_requires_review(client, portal_user, web_runtime, monkeypatch, locale, prompt):
    from web.models import SpecDraft
    import web.job_worker as worker
    client.force_login(portal_user)
    monkeypatch.setattr(settings, 'APPFORGE_PROMPT_NORMALIZATION', 'provider')
    normalize = Mock(return_value='Create a library catalog for Book with 10 copies.')
    monkeypatch.setattr(worker, 'normalize_prompt', normalize)
    response = _enqueue_preparation(client, {'prompt': prompt, 'locale': locale, 'theme': 'midnight'})
    assert response.status_code == 202
    job = _execute_job(client, response, web_runtime)
    assert job.status == 'succeeded'
    draft = SpecDraft.objects.get(pk=job.draft_id)
    assert draft.original_prompt == prompt and draft.prompt_locale == locale
    if locale == 'en':
        normalize.assert_not_called()
        assert draft.interpreted_prompt == ''
        web_runtime.spec_generator.assert_called_once_with(prompt=prompt.strip(), theme='midnight')
        return
    normalize.assert_called_once_with(prompt, locale)
    assert draft.interpreted_prompt == normalize.return_value and not draft.interpretation_confirmed
    assert draft.usage['token_accounting'] == 'unknown' and draft.usage['tokens'] is None
    blocked = client.post(f'/drafts/{draft.pk}/build/', {'revision': draft.revision, 'interpretation_confirmed': 'yes'})
    assert blocked.status_code == 409 and blocked.json()['error_code'] == 'INTERPRETATION_REVIEW_REQUIRED'
    from django.contrib.auth import get_user_model
    other = get_user_model().objects.create_user(username='interpretation-other')
    client.force_login(other)
    assert client.post(f'/drafts/{draft.pk}/', {'revision': draft.revision, 'action': 'confirm_interpretation', 'confirmed': 'yes'}).status_code == 404
    client.force_login(portal_user)
    assert client.post(f'/drafts/{draft.pk}/', {'revision': draft.revision, 'action': 'confirm_interpretation'}).status_code == 400
    reviewed = client.post(f'/drafts/{draft.pk}/', {'revision': draft.revision, 'action': 'confirm_interpretation', 'confirmed': 'yes'})
    assert reviewed.status_code == 302
    draft.refresh_from_db()
    assert draft.interpretation_confirmed and draft.revision == 2
    assert client.post(f'/drafts/{draft.pk}/build/', {'revision': draft.revision}).status_code == 202


def test_prompt_language_disabled_unknown_and_interpreter_failure(client, portal_user, web_runtime, monkeypatch):
    from web.models import SpecDraft, QuotaReservation
    from generator.prompt_language import InterpretationError
    import web.job_worker as worker
    client.force_login(portal_user)
    monkeypatch.setattr(settings, 'APPFORGE_PROMPT_NORMALIZATION', 'disabled')
    assert _enqueue_preparation(client, {'prompt': 'नमस्ते', 'locale': 'hi', 'theme': 'midnight'}).status_code == 503
    assert _enqueue_preparation(client, {'prompt': 'test', 'locale': 'fr', 'theme': 'midnight'}).status_code == 400
    assert not SpecDraft.objects.exists()
    monkeypatch.setattr(settings, 'APPFORGE_PROMPT_NORMALIZATION', 'provider')
    monkeypatch.setattr(worker, 'normalize_prompt', Mock(side_effect=InterpretationError('private')))
    response = _enqueue_preparation(client, {'prompt': 'नमस्ते', 'locale': 'hi', 'theme': 'midnight'})
    job = _execute_job(client, response, web_runtime)
    assert job.status == 'failed' and job.error_code == 'INTERPRETATION_FAILED'
    assert job.draft.spec is None
    assert not QuotaReservation.objects.filter(draft=job.draft).exists()
    public = client.get(response.json()['status_url']).json()
    assert 'private' not in public['message'] and 'clearer' in public['message']


def test_prompt_language_idempotency_includes_locale(client, portal_user, monkeypatch):
    client.force_login(portal_user)
    monkeypatch.setattr(settings, 'APPFORGE_PROMPT_NORMALIZATION', 'provider')
    key = 'b' * 32
    first = client.post('/generate/', {'prompt': 'Library Book', 'theme': 'midnight', 'locale': 'hi'}, HTTP_IDEMPOTENCY_KEY=key)
    same = client.post('/generate/', {'prompt': 'Library Book', 'theme': 'midnight', 'locale': 'hi'}, HTTP_IDEMPOTENCY_KEY=key)
    different = client.post('/generate/', {'prompt': 'Library Book', 'theme': 'midnight', 'locale': 'mr'}, HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == same.status_code == 202 and first.json()['job_id'] == same.json()['job_id']
    assert different.status_code == 409


def test_interpreted_requirements_still_block_build(client, portal_user, owned_draft):
    from web.requirements import draft_requirements
    client.force_login(portal_user)
    owned_draft.prompt_locale = 'hi'
    owned_draft.original_prompt = 'Book की quantity ऋणात्मक नहीं हो सकती।'
    owned_draft.interpreted_prompt = 'Book.quantity cannot be negative.'
    owned_draft.interpretation_confirmed = True
    owned_draft.save()
    rows = draft_requirements(owned_draft)
    assert any(row['category'] == 'nonnegative' and row['status'] == 'missing' for row in rows)
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert response.status_code == 409 and response.json()['error_code'] == 'REQUIREMENTS_UNRESOLVED'


def test_deployment_help_success_idempotency_and_owner_access(client, portal_user):
    import uuid
    from django.contrib.auth import get_user_model
    from web.models import DeploymentHelpRequest, GenerationRequest
    build = GenerationRequest.objects.create(owner=portal_user, client_ip='127.0.0.1', prompt='test', theme='midnight', app_name='TestBuild', status='completed')
    client.force_login(portal_user)
    page = client.get(f'/deployment-help/?build={build.pk}')
    assert page.status_code == 200 and b'deployment-help-react' in page.content
    key = uuid.uuid4()
    data = {'build': build.pk, 'reply_email': 'reply@example.test', 'issue': 'The build command fails during setup.', 'platform': 'Example host', 'request_key': str(key)}
    with patch('django.core.mail.send_mail', side_effect=AssertionError('Help requests must not send mail')):
        response = client.post('/deployment-help/', data)
    assert response.status_code == 302
    item = DeploymentHelpRequest.objects.get(owner=portal_user)
    assert response.url == f'/deployment-help/{item.pk}/' and item.status == 'new'
    assert client.get(response.url).status_code == 200
    assert client.post('/deployment-help/', data).url == response.url
    assert DeploymentHelpRequest.objects.count() == 1
    assert client.post('/deployment-help/', {**data, 'issue': 'A changed issue'}).status_code == 409
    assert DeploymentHelpRequest.objects.get(pk=item.pk).issue == data['issue']
    other = get_user_model().objects.create_user(username='help-other')
    client.force_login(other)
    assert client.get(response.url).status_code == 404
    assert client.post('/deployment-help/', {**data, 'request_key': str(uuid.uuid4())}).status_code == 400
    assert DeploymentHelpRequest.objects.count() == 1


def test_deployment_help_validation_empty_state_and_no_secret_reflection(client, portal_user):
    import uuid
    from web.models import DeploymentHelpRequest, GenerationRequest
    assert client.get('/deployment-help/').url == '/accounts/login/?next=/deployment-help/'
    client.force_login(portal_user)
    empty = client.get('/deployment-help/')
    assert empty.status_code == 200 and b'no completed builds yet' in empty.content.lower()
    pending = GenerationRequest.objects.create(owner=portal_user, client_ip='x', prompt='x', theme='midnight', status='pending')
    complete = GenerationRequest.objects.create(owner=portal_user, client_ip='x', prompt='x', theme='midnight', status='completed')
    data = {'build': complete.pk, 'reply_email': 'not-email', 'issue': '', 'platform': '', 'request_key': str(uuid.uuid4())}
    assert client.post('/deployment-help/', data).status_code == 400
    assert client.post('/deployment-help/', {**data, 'build': pending.pk, 'reply_email': 'reply@example.test', 'issue': 'setup failed'}).status_code == 400
    for secret in ('password=not-a-real-credential', 'DB_PASSWORD=not-a-real-credential', 'postgresql://user:placeholder@db.invalid/app'):
        response = client.post('/deployment-help/', {**data, 'reply_email': 'reply@example.test', 'issue': secret})
        assert response.status_code == 400 and secret.encode() not in response.content
    assert not DeploymentHelpRequest.objects.exists()
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(portal_user)
    assert strict.post('/deployment-help/', data).status_code == 403


def test_deployment_help_links_only_on_completed_owned_builds(client, portal_user):
    from web.models import GenerationRequest
    client.force_login(portal_user)
    completed = GenerationRequest.objects.create(owner=portal_user, client_ip='x', prompt='x', theme='midnight', status='completed')
    pending = GenerationRequest.objects.create(owner=portal_user, client_ip='x', prompt='x', theme='midnight', status='pending')
    response = client.get(f'/builds/{completed.pk}/')
    assert f'/deployment-help/?build={completed.pk}'.encode() in response.content
    response = client.get(f'/builds/{pending.pk}/')
    assert b'/deployment-help/?build=' not in response.content


def test_deployment_help_admin_queue_requires_staff_permission(client, portal_user):
    import uuid
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from web.models import DeploymentHelpRequest, GenerationRequest
    build = GenerationRequest.objects.create(owner=portal_user, client_ip='x', prompt='x', theme='midnight', status='completed')
    item = DeploymentHelpRequest.objects.create(owner=portal_user, build=build, request_key=uuid.uuid4(), reply_email='reply@example.test', issue='Setup failed.')
    client.force_login(portal_user)
    assert client.get('/admin/web/deploymenthelprequest/').status_code == 302
    unprivileged = get_user_model().objects.create_user(username='help-no-permission', is_staff=True)
    client.force_login(unprivileged)
    assert client.get('/admin/web/deploymenthelprequest/').status_code == 403
    staff = get_user_model().objects.create_user(username='help-staff', is_staff=True)
    staff.user_permissions.add(*Permission.objects.filter(content_type__app_label='web', content_type__model='deploymenthelprequest', codename__in=['view_deploymenthelprequest', 'change_deploymenthelprequest']))
    client.force_login(staff)
    assert client.get('/admin/web/deploymenthelprequest/').status_code == 200
    response = client.post(f'/admin/web/deploymenthelprequest/{item.pk}/change/', {'status': 'in_review', '_save': 'Save'})
    assert response.status_code == 302
    item.refresh_from_db()
    assert item.status == 'in_review'
    client.force_login(portal_user)
    assert b'In review' in client.get(f'/deployment-help/{item.pk}/').content


def _workspace_artifact_state():
    paths = [
        _ROOT / "data" / name
        for name in ("appforge_web.sqlite3", "appforge_web.sqlite3-wal",
                     "appforge_web.sqlite3-shm", "stats.jsonl")
    ]
    for directory in ("generated_output", ".cache", "blueprints/candidates"):
        base = _ROOT / directory
        paths.extend(path for path in base.rglob("*") if path.is_file())
    # Metadata only: never open or copy a workspace database or artifact.
    return {str(path): (path.stat().st_size, path.stat().st_mtime_ns)
            for path in paths if path.is_file()}


@pytest.fixture(scope="module")
def web_runtime(tmp_path_factory):
    root = tmp_path_factory.mktemp("isolated_web")
    before = _workspace_artifact_state()

    def forbidden(*args, **kwargs):
        pytest.fail("Web tests must not load dotenv, access providers, or use the network")

    with pytest.MonkeyPatch.context() as mp:
        for name in ('APPFORGE_POSTGRES_HOST', 'APPFORGE_POSTGRES_DB', 'APPFORGE_POSTGRES_USER', 'APPFORGE_POSTGRES_PASSWORD', 'APPFORGE_POSTGRES_PORT', 'APPFORGE_POSTGRES_SCHEMA', 'APPFORGE_POSTGRES_SSLROOTCERT'):
            mp.delenv(name, raising=False)
        for name in ('GOOGLE_OAUTH_CLIENT_ID', 'GOOGLE_OAUTH_CLIENT_SECRET', 'APPFORGE_EMAIL_HOST', 'APPFORGE_EMAIL_PORT', 'APPFORGE_EMAIL_USER', 'APPFORGE_EMAIL_PASSWORD', 'APPFORGE_FROM_EMAIL', 'APPFORGE_EMAIL_BACKEND', 'APPFORGE_BREVO_API_KEY', 'APPFORGE_GMAIL_CREDENTIALS_FILE'):
            mp.delenv(name, raising=False)
        guards = []
        for target, name in ((socket, "create_connection"), (socket, "getaddrinfo"),
                             (socket.socket, "connect"), (socket.socket, "connect_ex"),
                             (socket.socket, "sendto")):
            guard = Mock(side_effect=forbidden)
            mp.setattr(target, name, guard)
            guards.append(guard)

        # Suppress the settings module's startup loader before importing it.
        with patch("dotenv.load_dotenv", return_value=False):
            config_module = importlib.import_module("web.settings")
        config = {name: getattr(config_module, name)
                  for name in dir(config_module) if name.isupper()}
        config.update(
            DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3",
                                   "NAME": root / "web.sqlite3"}},
            BASE_DIR=root, MEDIA_ROOT=root / "generated_output",
            STATIC_ROOT=root / "staticfiles", DEBUG=True,
            SECRET_KEY="web-tests-only", APPFORGE_DAILY_GENERATION_LIMIT=5, APPFORGE_IP_DAILY_LIMIT=5,
            MAILERS={'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}, DEFAULT_FROM_EMAIL='test@example.test',
            GOOGLE_SIGNIN_ENABLED=False,
        )
        if settings.configured:
            pytest.fail("Web test setup requires Django to be unconfigured before its fixture")
        settings.configure(**config)
        django.setup()

        from django.db.backends.sqlite3.base import Database
        original_connect = Database.connect

        def temporary_connect(database, *args, **kwargs):
            assert pathlib.Path(database).resolve().is_relative_to(root.resolve())
            return original_connect(database, *args, **kwargs)

        mp.setattr(Database, "connect", temporary_connect)
        from web import views
        from generator import generate, llm, make_blueprints, make_dataset
        import dotenv

        for module in (dotenv, config_module, llm, make_blueprints, make_dataset):
            guard = Mock(side_effect=forbidden)
            mp.setattr(module, "load_dotenv", guard)
            guards.append(guard)
        for module, name in ((llm, "build_provider_pool"), (make_dataset, "build_provider_pool"),
                             (make_dataset.GroqProvider, "_init_client"),
                             (make_dataset.GeminiProvider, "_init_client"), (llm, "generate_spec")):
            guard = Mock(side_effect=forbidden)
            mp.setattr(module, name, guard)
            guards.append(guard)

        mp.setattr(views, "_ROOT", root)
        for name, path in (("_DEFAULT_CACHE_DIR", root / "cache"),
                           ("_DEFAULT_CANDIDATES_DIR", root / "candidates"),
                           ("_DEFAULT_STATS_FILE", root / "stats.jsonl")):
            mp.setattr(llm, name, path)
        (root / "themes").mkdir()
        (root / "themes" / "themes.json").write_bytes((_ROOT / "themes" / "themes.json").read_bytes())

        def fake_spec(*, prompt, theme):
            spec = llm.AppSpec.model_validate({
                "app_name": "WebTestApp", "theme": theme, "roles": ["admin"],
                "entities": [{"name": "Entry", "fields": [{"name": "title", "type": "text"}],
                              "permissions": {"admin": "crud"}}],
            })
            return spec, {"source": "blueprint", "total_tokens": 0, "latency": 0.0}

        spec_generator = Mock(side_effect=fake_spec)
        mp.setattr(views, "generate_spec", spec_generator)

        # Wrap the shared pytest child environment; keep web-specific settings.
        original_env = generate._generated_project_env

        def child_env(env_extra=None):
            env = original_env(env_extra)
            env["DEBUG"] = "True"
            env["SECRET_KEY"] = "web-tests-only"
            return env

        mp.setattr(generate, "_generated_project_env", child_env)
        try:
            call_command("migrate", verbosity=0, interactive=False)
            assert pathlib.Path(connections["default"].settings_dict["NAME"]).resolve() == root / "web.sqlite3"
            assert (root / "web.sqlite3").is_file()
            yield SimpleNamespace(root=root, spec_generator=spec_generator, guards=guards)
        finally:
            connections.close_all()
            assert _workspace_artifact_state() == before
            for guard in guards:
                guard.assert_not_called()


@pytest.fixture(autouse=True)
def isolated_web_test(web_runtime, request):
    # Roll back only the temporary database; never flush workspace records.
    web_runtime.spec_generator.reset_mock()
    if "committed_web_database" in request.fixturenames:
        yield
        return
    with transaction.atomic():
        yield
        transaction.set_rollback(True)


@pytest.fixture
def client():
    return Client()


@pytest.fixture
def portal_user():
    from django.contrib.auth import get_user_model
    return get_user_model().objects.create_user(username="portal-owner", password="Portal-check-9!bR")


@pytest.fixture
def logged_in(client, portal_user):
    client.force_login(portal_user)


def _enqueue_preparation(client, data, **kwargs):
    """Submit one unique request without executing preparation in the POST."""
    import uuid
    kwargs.setdefault('HTTP_IDEMPOTENCY_KEY', uuid.uuid4().hex)
    return client.post('/generate/', data, **kwargs)


def _execute_job(client, response, web_runtime, *, provider=None, output_root=None):
    from web.jobs import claim_next
    from web.job_worker import run_claimed
    from web.models import BackgroundJob
    assert response.status_code == 202
    info = response.json()
    assert client.get(info['status_url']).json()['status'] == 'queued'
    job = claim_next()
    assert job is not None and job.pk == info['job_id']
    before = web_runtime.spec_generator.call_count
    result = run_claimed(job, provider=provider or web_runtime.spec_generator,
                         output_root=output_root or web_runtime.root / 'generated_output')
    job.refresh_from_db()
    state = client.get(info['status_url']).json()['status']
    assert state == ('succeeded' if result else 'failed')
    if job.operation == 'build':
        assert web_runtime.spec_generator.call_count == before
    return job


def _prepare_and_build(client, data, web_runtime, **kwargs):
    """Submit, execute and inspect each stage without simulating an HTTP response."""
    response = _enqueue_preparation(client, data, **kwargs)
    if response.status_code != 202:
        return response, None
    job = _execute_job(client, response, web_runtime)
    assert job.status == 'succeeded'
    assert client.get(f'/drafts/{job.draft_id}/').status_code == 200
    headers = {key: value for key, value in kwargs.items() if key != 'content_type' and key != 'HTTP_IDEMPOTENCY_KEY'}
    response = client.post(f'/drafts/{job.draft_id}/build/', {'revision': job.revision}, **headers)
    if response.status_code != 202:
        return response, None
    return response, _execute_job(client, response, web_runtime)


def test_signup_validates_and_logs_in(client):
    from django.contrib.auth import get_user_model
    from django.core import mail
    import re
    assert client.get("/accounts/signup/").status_code == 200
    response = client.post("/accounts/signup/", {
        "username": "new-builder", "email": "new@example.test", "password1": "Portal-check-7!aQ", "password2": "Portal-check-7!aQ",
    })
    assert response.status_code == 302 and response.url == "/accounts/signup/verify/"
    assert not get_user_model().objects.filter(username="new-builder").exists()
    code = re.search(r'\b\d{6}\b', mail.outbox[-1].body).group()
    response = client.post('/accounts/signup/verify/', {'code': code})
    assert response.status_code == 302 and response.url == '/workbench/'
    user = get_user_model().objects.get(username="new-builder")
    assert user.check_password("Portal-check-7!aQ")
    assert client.session["_auth_user_id"] == str(user.pk)
    client.post('/accounts/logout/')
    response = client.post('/accounts/login/', {'username': 'new@example.test', 'password': 'Portal-check-7!aQ'})
    assert response.status_code == 302 and client.session['_auth_user_id'] == str(user.pk)


def test_email_code_wrong_expired_replay_and_storage(client):
    from django.core import mail
    from django.utils import timezone
    from datetime import timedelta
    from web.models import EmailSignupChallenge
    import re
    data = {'username': 'email-check', 'email': 'email-check@example.test', 'password1': 'Portal-check-7!aQ', 'password2': 'Portal-check-7!aQ'}
    assert client.post('/accounts/signup/', data).status_code == 302
    code = re.search(r'\b\d{6}\b', mail.outbox[-1].body).group()
    challenge = EmailSignupChallenge.objects.get(pk=client.session['signup_challenge'])
    assert code not in challenge.code_digest and code not in str(dict(client.session))
    bad = '000000' if code != '000000' else '111111'
    assert client.post('/accounts/signup/verify/', {'code': bad}).status_code == 200
    challenge.refresh_from_db()
    assert challenge.attempts == 1
    challenge.expires_at = timezone.now() - timedelta(seconds=1)
    challenge.save(update_fields=['expires_at'])
    assert client.post('/accounts/signup/verify/', {'code': code}).status_code == 200
    challenge.expires_at = timezone.now() + timedelta(minutes=1)
    challenge.save(update_fields=['expires_at'])
    assert client.post('/accounts/signup/verify/', {'code': code}).status_code == 302
    challenge.refresh_from_db()
    assert challenge.consumed and challenge.code_digest == '' and challenge.password_hash == ''
    session = client.session
    session['signup_challenge'] = str(challenge.pk)
    session.save()
    assert client.post('/accounts/signup/verify/', {'code': code}).status_code == 200


def test_signup_resend_cooldown_limit_and_attempt_limit(client):
    from django.core import mail
    from django.utils import timezone
    from datetime import timedelta
    from web.models import EmailSignupChallenge
    import re
    data = {'username': 'cooldown', 'email': 'cooldown@example.test', 'password1': 'Portal-check-7!aQ', 'password2': 'Portal-check-7!aQ'}
    client.post('/accounts/signup/', data)
    first = re.search(r'\b\d{6}\b', mail.outbox[-1].body).group()
    count = len(mail.outbox)
    assert client.post('/accounts/signup/resend/').status_code == 302
    assert len(mail.outbox) == count
    challenge = EmailSignupChallenge.objects.get(pk=client.session['signup_challenge'])
    challenge.last_sent_at = timezone.now() - timedelta(seconds=61)
    challenge.save(update_fields=['last_sent_at'])
    with patch('web.auth.secrets.randbelow', return_value=123456 if first != '123456' else 654321):
        client.post('/accounts/signup/resend/')
    assert len(mail.outbox) == count + 1
    assert client.post('/accounts/signup/verify/', {'code': first}).status_code == 200
    challenge.refresh_from_db()
    challenge.attempts = 5
    challenge.save(update_fields=['attempts'])
    current = re.search(r'\b\d{6}\b', mail.outbox[-1].body).group()
    assert client.post('/accounts/signup/verify/', {'code': current}).status_code == 200


def test_existing_email_signup_response_does_not_disclose_account(client, portal_user):
    from django.core import mail
    from web.models import EmailSignupChallenge
    portal_user.email = 'existing@example.test'
    portal_user.save(update_fields=['email'])
    data = {'username': 'different', 'email': 'existing@example.test', 'password1': 'Portal-check-7!aQ', 'password2': 'Portal-check-7!aQ'}
    response = client.post('/accounts/signup/', data)
    assert response.status_code == 302 and response.url == '/accounts/signup/verify/'
    challenge = EmailSignupChallenge.objects.get(pk=client.session['signup_challenge'])
    assert challenge.decoy and len(mail.outbox) and 'code is' not in mail.outbox[-1].body


def test_signup_requires_sender_configuration(client, monkeypatch):
    from web.models import EmailSignupChallenge
    monkeypatch.setattr(settings, 'DEFAULT_FROM_EMAIL', '')
    response = client.post('/accounts/signup/', {'username': 'new-builder', 'email': 'new@example.test',
                           'password1': 'Portal-check-7!aQ', 'password2': 'Portal-check-7!aQ'})
    assert response.status_code == 200 and b'temporarily unavailable' in response.content
    assert not EmailSignupChallenge.objects.exists()


def test_signup_send_failure_stays_on_form_and_allows_code_entry(client):
    from web.models import EmailSignupChallenge
    with patch('web.auth._deliver_code', return_value=False):
        response = client.post('/accounts/signup/', {'username':'pending-test', 'email':'pending@example.test',
            'password1':'Portal-check-7!aQ', 'password2':'Portal-check-7!aQ'})
    assert response.status_code == 200
    assert b'Create an Anuvadak account' in response.content
    assert b'could not confirm email delivery' in response.content
    assert b'/accounts/signup/verify/' in response.content
    assert EmailSignupChallenge.objects.filter(pk=client.session['signup_challenge']).exists()


def _use_gmail(monkeypatch, tmp_path):
    path = tmp_path / 'synthetic-token.json'
    path.write_text(json.dumps({'client_id':'fake-client', 'client_secret':'fake-secret',
        'refresh_token':'fake-refresh', 'token_uri':'https://oauth2.googleapis.com/token',
        'account':'anuvadak01@gmail.com', 'scopes':['https://www.googleapis.com/auth/gmail.send']}))
    monkeypatch.setattr(settings, 'DEFAULT_FROM_EMAIL', 'anuvadak01@gmail.com')
    monkeypatch.setattr(settings, 'MAILERS', {'default': {'BACKEND': 'web.email_backends.GmailEmailBackend',
        'OPTIONS': {'credentials_file': str(path), 'timeout': 10}}})
    return path


def test_signup_email_branding_preserves_leading_zero_and_mime(client, monkeypatch, tmp_path):
    import base64
    from email import message_from_bytes
    _use_gmail(monkeypatch, tmp_path)
    refresh = SimpleNamespace(status_code=200, json=lambda: {'access_token': 'fake-access'})
    with patch('web.auth.secrets.randbelow', return_value=42), \
         patch('web.email_backends.requests.post', side_effect=[refresh, SimpleNamespace(status_code=200)]) as post:
        assert client.post('/accounts/signup/', _brevo_signup_data()).status_code == 302
    msg = message_from_bytes(base64.urlsafe_b64decode(post.call_args_list[1].kwargs['json']['raw']))
    parts = list(msg.walk())
    plain = next(part.get_payload(decode=True).decode() for part in parts if part.get_content_type() == 'text/plain')
    html = next(part.get_payload(decode=True).decode() for part in parts if part.get_content_type() == 'text/html')
    logo = next(part for part in parts if part.get_content_type() == 'image/png')
    assert msg['Subject'] == 'Verify your Anuvadak email'
    assert '000042' in plain and '000042' in html and '10 minutes' in plain and '10 minutes' in html
    assert 'verification page' in plain and "If you didn't request this code" in plain
    assert 'cid:anuvadak-logo' in html and logo['Content-ID'] == '<anuvadak-logo>'
    assert logo.get_content_disposition() == 'inline' and logo.get_payload(decode=True).startswith(b'\x89PNG')


def test_brevo_branded_email_keeps_html_and_text_without_cid(client, monkeypatch):
    _use_brevo(monkeypatch)
    with patch('web.auth.secrets.randbelow', return_value=42), \
         patch('web.email_backends.requests.post', return_value=SimpleNamespace(status_code=201)) as post:
        assert client.post('/accounts/signup/', _brevo_signup_data()).status_code == 302
    payload = post.call_args.kwargs['json']
    assert payload['subject'] == 'Verify your Anuvadak email'
    assert '000042' in payload['textContent'] and '000042' in payload['htmlContent']
    assert 'Anuvadak' in payload['htmlContent'] and 'cid:' not in payload['htmlContent']


def test_smtp_branded_email_contains_inline_logo(client, monkeypatch):
    from email import message_from_bytes
    monkeypatch.setattr(settings, 'MAILERS', {'default': {'BACKEND':'django.core.mail.backends.smtp.EmailBackend',
        'OPTIONS': {'host':'smtp.example.test', 'port':587, 'use_tls':True}}})
    with patch('web.auth.secrets.randbelow', return_value=42), \
         patch('django.core.mail.backends.smtp.DNS_NAME.get_fqdn', return_value='localhost'), \
         patch('django.core.mail.backends.smtp.smtplib.SMTP') as smtp:
        assert client.post('/accounts/signup/', _brevo_signup_data()).status_code == 302
    sent = smtp.return_value.sendmail.call_args.args[2]
    parts = list(message_from_bytes(sent).walk())
    assert any(part.get_content_type() == 'text/html' for part in parts)
    assert any(part.get_content_type() == 'image/png' and part['Content-ID'] == '<anuvadak-logo>' for part in parts)


def test_confirmation_only_after_commit_and_single_use(client, monkeypatch):
    from django.core import mail
    from django.test import TestCase
    from web.models import EmailSignupChallenge
    monkeypatch.setattr(settings, 'APPFORGE_PUBLIC_URL', 'https://app.example.test', raising=False)
    before = len(getattr(mail, 'outbox', []))
    with patch('web.auth.secrets.randbelow', return_value=42):
        assert client.post('/accounts/signup/', _brevo_signup_data()).status_code == 302
    challenge = EmailSignupChallenge.objects.get(pk=client.session['signup_challenge'])
    with TestCase.captureOnCommitCallbacks(execute=True) as callbacks:
        assert client.post('/accounts/signup/verify/', {'code':'999999'}).status_code == 200
    assert not callbacks and len(mail.outbox) == before + 1
    with TestCase.captureOnCommitCallbacks(execute=True) as callbacks:
        assert client.post('/accounts/signup/resend/').status_code == 302
    assert not callbacks and len(mail.outbox) == before + 1
    with TestCase.captureOnCommitCallbacks(execute=True) as callbacks:
        assert client.post('/accounts/signup/verify/', {'code':'000042'}).status_code == 302
    assert len(callbacks) == 1 and len(mail.outbox) == before + 2
    confirmation = mail.outbox[-1]
    assert confirmation.subject == 'Your Anuvadak account is confirmed'
    assert 'verified and ready' in confirmation.body
    assert 'https://app.example.test/accounts/login/' in confirmation.alternatives[0].content
    assert confirmation.attachments[0]['Content-ID'] == '<anuvadak-logo>'
    session = client.session; session['signup_challenge'] = str(challenge.pk); session.save()
    with TestCase.captureOnCommitCallbacks(execute=True) as callbacks:
        assert client.post('/accounts/signup/verify/', {'code':'000042'}).status_code == 200
    assert not callbacks and len(mail.outbox) == before + 2


def test_confirmation_rollback_and_delivery_failure_are_safe(client, monkeypatch, caplog):
    from django.contrib.auth import get_user_model
    from django.db import IntegrityError
    from django.test import TestCase
    with patch('web.auth.secrets.randbelow', return_value=42):
        client.post('/accounts/signup/', _brevo_signup_data())
    with patch('web.auth.login', side_effect=IntegrityError('sensitive-provider-detail')), \
         TestCase.captureOnCommitCallbacks(execute=True) as callbacks:
        assert client.post('/accounts/signup/verify/', {'code':'000042'}).status_code == 200
    assert not callbacks and not get_user_model().objects.filter(username='brevo-builder').exists()
    with patch('web.auth.create_message', side_effect=RuntimeError('sensitive-provider-detail')), \
         TestCase.captureOnCommitCallbacks(execute=True) as callbacks:
        assert client.post('/accounts/signup/verify/', {'code':'000042'}).status_code == 302
    assert len(callbacks) == 1 and get_user_model().objects.filter(username='brevo-builder').exists()
    assert 'Account confirmation email delivery failed.' in caplog.text
    assert 'sensitive-provider-detail' not in caplog.text


@pytest.mark.parametrize('value', ['', 'javascript:alert(1)', 'https://user:pass@example.test', 'https://example.test/path'])
def test_confirmation_without_valid_app_url_has_no_button(web_runtime, monkeypatch, value):
    from web.transactional_email import create_message
    monkeypatch.setattr(settings, 'APPFORGE_PUBLIC_URL', value, raising=False)
    message = create_message('confirmation', 'fake@example.test')
    assert 'Return to Anuvadak to sign in.' in message.body
    assert 'Sign in to Anuvadak</a>' not in message.alternatives[0].content


def test_gmail_signup_refresh_send_and_verification(client, monkeypatch, tmp_path):
    import base64
    from email import message_from_bytes
    from django.contrib.auth import get_user_model
    _use_gmail(monkeypatch, tmp_path)
    refresh = SimpleNamespace(status_code=200, json=lambda: {'access_token': 'fake-access'})
    with patch('web.auth.secrets.randbelow', return_value=123456), \
         patch('web.email_backends.requests.post', side_effect=[refresh, SimpleNamespace(status_code=200)]) as post:
        response = client.post('/accounts/signup/', _brevo_signup_data())
    assert response.status_code == 302 and post.call_count == 2
    assert post.call_args_list[0].args[0] == 'https://oauth2.googleapis.com/token'
    call = post.call_args_list[1]
    assert call.args[0] == 'https://gmail.googleapis.com/gmail/v1/users/me/messages/send'
    assert call.kwargs['allow_redirects'] is False and call.kwargs['timeout'] == 10
    mail = message_from_bytes(base64.urlsafe_b64decode(call.kwargs['json']['raw']))
    assert mail['From'] == 'anuvadak01@gmail.com' and mail['To'] == 'brevo@example.test'
    parts = list(mail.walk())
    assert any(part.get_content_type() == 'text/plain' and '123456' in part.get_payload(decode=True).decode() for part in parts)
    assert any(part.get_content_type() == 'text/html' and '123456' in part.get_payload(decode=True).decode() for part in parts)
    assert any(part.get_content_type() == 'image/png' and part['Content-ID'] == '<anuvadak-logo>' for part in parts)
    assert client.post('/accounts/signup/verify/', {'code':'123456'}).status_code == 302
    assert get_user_model().objects.filter(username='brevo-builder').exists()


@pytest.mark.parametrize('failure', ['missing', 'refresh_rejected', 'send_rejected', 'timeout'])
def test_gmail_failures_are_safe_and_never_retry(client, monkeypatch, tmp_path, caplog, failure):
    import requests
    path = _use_gmail(monkeypatch, tmp_path)
    refresh = SimpleNamespace(status_code=200, json=lambda: {'access_token': 'fake-access'})
    if failure == 'missing':
        path.unlink()
    responses = {'refresh_rejected': [SimpleNamespace(status_code=401)],
                 'send_rejected': [refresh, SimpleNamespace(status_code=503)],
                 'timeout': [refresh, requests.Timeout('fake-secret fake-access')]}.get(failure, [])
    with patch('web.email_backends.requests.post', side_effect=responses) as post:
        response = client.post('/accounts/signup/', _brevo_signup_data())
    assert response.status_code == 200 and b'could not confirm email delivery' in response.content
    assert b'fake-secret' not in response.content and 'fake-access' not in caplog.text
    assert post.call_count == {'missing':0, 'refresh_rejected':1, 'send_rejected':2, 'timeout':2}[failure]


def test_gmail_rejects_wrong_sender_without_network(client, monkeypatch, tmp_path):
    _use_gmail(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, 'DEFAULT_FROM_EMAIL', 'wrong@example.test')
    with patch('web.email_backends.requests.post') as post:
        response = client.post('/accounts/signup/', _brevo_signup_data())
    assert response.status_code == 200 and b'could not confirm email delivery' in response.content
    post.assert_not_called()


def _use_brevo(monkeypatch, key='test-only-brevo-key'):
    monkeypatch.setattr(settings, 'MAILERS', {'default': {
        'BACKEND': 'web.email_backends.BrevoEmailBackend',
        'OPTIONS': {'api_key': key, 'timeout': 10},
    }})


def _brevo_signup_data():
    return {'username': 'brevo-builder', 'email': 'brevo@example.test',
            'password1': 'Portal-check-7!aQ', 'password2': 'Portal-check-7!aQ'}


def test_brevo_signup_sends_once_and_verifies(client, monkeypatch):
    from django.contrib.auth import get_user_model
    _use_brevo(monkeypatch)
    with patch('web.auth.secrets.randbelow', return_value=123456), \
         patch('web.email_backends.requests.post', return_value=SimpleNamespace(status_code=201)) as post:
        response = client.post('/accounts/signup/', _brevo_signup_data())
    assert response.status_code == 302 and response.url == '/accounts/signup/verify/'
    post.assert_called_once()
    args, kwargs = post.call_args
    assert args == ('https://api.brevo.com/v3/smtp/email',)
    assert kwargs['headers']['api-key'] == 'test-only-brevo-key'
    assert kwargs['json']['sender'] == {'email': 'test@example.test'}
    assert kwargs['json']['to'] == [{'email': 'brevo@example.test'}]
    assert '123456' in kwargs['json']['textContent']
    assert kwargs['timeout'] == 10 and kwargs['allow_redirects'] is False
    assert client.post('/accounts/signup/verify/', {'code': '123456'}).status_code == 302
    assert get_user_model().objects.filter(username='brevo-builder').exists()
    assert client.post('/accounts/signup/verify/', {'code': '123456'}).status_code == 200


def test_brevo_missing_key_shows_safe_retry_without_http(client, monkeypatch):
    from web.models import EmailSignupChallenge
    _use_brevo(monkeypatch, '')
    with patch('web.email_backends.requests.post') as post:
        response = client.post('/accounts/signup/', _brevo_signup_data())
    post.assert_not_called()
    assert response.status_code == 200 and b'could not confirm email delivery' in response.content
    assert EmailSignupChallenge.objects.count() == 1


@pytest.mark.parametrize('failure', ['rejected', 'timeout'])
def test_brevo_failure_is_safe_and_does_not_retry(client, monkeypatch, caplog, failure):
    import requests
    from web.models import EmailSignupChallenge
    _use_brevo(monkeypatch)
    result = SimpleNamespace(status_code=400, text='raw-provider-secret')
    error = requests.Timeout('raw-provider-secret test-only-brevo-key')
    with patch('web.auth.secrets.randbelow', return_value=123456), \
         patch('web.email_backends.requests.post', return_value=result,
               side_effect=error if failure == 'timeout' else None) as post:
        response = client.post('/accounts/signup/', _brevo_signup_data())
        assert response.status_code == 200 and b'could not confirm email delivery' in response.content
        assert b'raw-provider-secret' not in response.content and b'test-only-brevo-key' not in response.content
        assert b'123456' not in response.content
        assert client.post('/accounts/signup/resend/').status_code == 302
        post.assert_called_once()
    assert 'raw-provider-secret' not in caplog.text and 'test-only-brevo-key' not in caplog.text
    challenge = EmailSignupChallenge.objects.get(pk=client.session['signup_challenge'])
    assert challenge.send_count == 1
    # A timeout may have occurred after delivery; the original code remains usable.
    assert client.post('/accounts/signup/verify/', {'code': '123456'}).status_code == 302


def test_brevo_failed_resend_keeps_cooldown_and_new_code_valid(client, monkeypatch):
    from datetime import timedelta
    from django.utils import timezone
    from web.models import EmailSignupChallenge
    _use_brevo(monkeypatch)
    with patch('web.auth.secrets.randbelow', return_value=111111), \
         patch('web.email_backends.requests.post', return_value=SimpleNamespace(status_code=201)):
        assert client.post('/accounts/signup/', _brevo_signup_data()).status_code == 302
    challenge = EmailSignupChallenge.objects.get(pk=client.session['signup_challenge'])
    challenge.last_sent_at = timezone.now() - timedelta(seconds=61)
    challenge.save(update_fields=['last_sent_at'])
    with patch('web.auth.secrets.randbelow', return_value=222222), \
         patch('web.email_backends.requests.post', return_value=SimpleNamespace(status_code=503)) as post:
        response = client.post('/accounts/signup/resend/')
        assert response.status_code == 200 and b'could not confirm email delivery' in response.content
        assert client.post('/accounts/signup/resend/').status_code == 302
        post.assert_called_once()
    assert client.post('/accounts/signup/verify/', {'code': '111111'}).status_code == 200
    assert client.post('/accounts/signup/verify/', {'code': '222222'}).status_code == 302


def test_signup_does_not_reuse_verified_secondary_email(client, portal_user):
    from allauth.account.models import EmailAddress
    from web.models import EmailSignupChallenge
    EmailAddress.objects.create(user=portal_user, email='secondary@example.test', verified=True, primary=False)
    response = client.post('/accounts/signup/', {'username': 'secondary-try', 'email': 'secondary@example.test',
                           'password1': 'Portal-check-7!aQ', 'password2': 'Portal-check-7!aQ'})
    assert response.status_code == 302 and response.url == '/accounts/signup/verify/'
    assert EmailSignupChallenge.objects.get(pk=client.session['signup_challenge']).decoy


def test_email_address_send_limit_applies_across_sessions(client):
    from django.core import mail
    data = {'username': 'repeated', 'email': 'same@example.test', 'password1': 'Portal-check-7!aQ', 'password2': 'Portal-check-7!aQ'}
    before = len(getattr(mail, 'outbox', []))
    for index in range(6):
        data['username'] = f'repeated{index}'
        assert client.post('/accounts/signup/', data, REMOTE_ADDR=f'192.0.2.{index+1}').status_code == 302
    assert len(mail.outbox) - before == 5


def test_email_rate_limit_survives_shorter_ip_window_cleanup(client):
    from django.core import mail
    from django.utils import timezone
    from datetime import timedelta
    from web.models import AuthenticationWindow
    data = {'username': 'bucket0', 'email': 'bucket@example.test', 'password1': 'Portal-check-7!aQ', 'password2': 'Portal-check-7!aQ'}
    for index in range(5):
        data['username'] = f'bucket{index}'
        client.post('/accounts/signup/', data, REMOTE_ADDR=f'198.51.100.{index+1}')
    AuthenticationWindow.objects.filter(key__startswith='e:').update(started_at=timezone.now()-timedelta(minutes=6))
    before = len(mail.outbox)
    data['username'] = 'bucket-new'
    client.post('/accounts/signup/', data, REMOTE_ADDR='198.51.100.6')
    assert len(mail.outbox) == before


@pytest.mark.parametrize('route', ['/accounts/signup/verify/', '/accounts/signup/resend/', '/accounts/google/login/'])
def test_verification_and_google_initiation_require_csrf(portal_user, route):
    strict = Client(enforce_csrf_checks=True)
    assert strict.post(route, {}).status_code == 403


def test_google_callback_signup_return_login_and_explicit_link(client, portal_user, monkeypatch):
    from urllib.parse import parse_qs, urlsplit
    from django.contrib.auth import get_user_model
    from allauth.socialaccount.models import SocialAccount
    from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
    from allauth.socialaccount.internal import jwtkit
    from cryptography.hazmat.primitives.asymmetric import rsa
    import jwt
    import time

    provider = dict(settings.SOCIALACCOUNT_PROVIDERS['google'])
    provider['APP'] = {'client_id': 'google-test-client', 'secret': 'google-test-secret'}
    monkeypatch.setattr(settings, 'SOCIALACCOUNT_PROVIDERS', {'google': provider})
    claims = {'iss': 'https://accounts.google.com', 'aud': 'google-test-client', 'sub': 'subject-test-1',
              'email': 'social@example.test', 'email_verified': True, 'iat': int(time.time()), 'exp': int(time.time()) + 600}
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = signing_key.public_key()
    monkeypatch.setattr(jwtkit, 'fetch_key', lambda *args: ('RS256', public_key))
    def token_data(adapter, request, app, oauth_client, pkce_code_verifier=None):
        assert pkce_code_verifier
        adapter.did_fetch_access_token = True
        return {'access_token': 'fake-access', 'id_token': jwt.encode(claims, signing_key, algorithm='RS256', headers={'kid': 'test-key'})}
    monkeypatch.setattr(GoogleOAuth2Adapter, 'get_access_token_data', token_data)

    def callback(process='login', next_url='/workbench/'):
        start = client.post('/accounts/google/login/', {'process': process, 'next': next_url})
        assert start.status_code == 302
        state = parse_qs(urlsplit(start.url).query)['state'][0]
        return client.get('/accounts/google/login/callback/', {'code': 'fake-code', 'state': state})

    response = callback()
    assert response.status_code == 302 and response.url == '/workbench/'
    social_user = get_user_model().objects.get(email='social@example.test')
    assert SocialAccount.objects.get(user=social_user).uid == 'subject-test-1'
    client.post('/accounts/logout/')
    # Small issuer clock differences are tolerated only for iat; expiry and
    # not-before checks must remain strict even on the retry path.
    claims['iat'] = int(time.time()) + 5
    assert callback().status_code == 302
    client.post('/accounts/logout/')
    claims['iat'] = int(time.time()) + 60
    assert callback().status_code != 302
    claims['iat'] = int(time.time()) + 5
    claims['exp'] = int(time.time()) - 1
    assert callback().status_code != 302
    claims['exp'] = int(time.time()) + 600
    claims['nbf'] = int(time.time()) + 5
    assert callback().status_code != 302
    claims.pop('nbf')
    claims['iss'] = 'https://invalid.example.test'
    assert callback().status_code != 302
    claims['iss'] = 'https://accounts.google.com'
    claims['aud'] = 'wrong-client'
    assert callback().status_code != 302
    claims['aud'] = 'google-test-client'
    claims['iat'] = int(time.time())
    assert callback().status_code == 302
    assert client.session['_auth_user_id'] == str(social_user.pk)
    client.post('/accounts/logout/')
    assert callback(next_url='https://example.org/escape').url == '/workbench/'
    client.post('/accounts/logout/')

    portal_user.email = 'existing@example.test'
    portal_user.save(update_fields=['email'])
    claims.update(sub='subject-test-2', email='existing@example.test')
    collision = callback()
    assert collision.status_code == 403
    assert b'Sign in to connect Google' in collision.content
    assert b'/accounts/login/' in collision.content
    assert not SocialAccount.objects.filter(uid='subject-test-2').exists()
    from allauth.account.models import EmailAddress
    EmailAddress.objects.create(user=portal_user, email='secondary@example.test', verified=False)
    claims.update(sub='secondary-subject', email='secondary@example.test')
    assert callback().status_code == 403
    assert not SocialAccount.objects.filter(uid='secondary-subject').exists()
    assert not get_user_model().objects.filter(email='secondary@example.test').exists()
    claims.update(sub='subject-test-2', email='existing@example.test')
    client.force_login(portal_user)
    assert callback('connect').status_code == 302
    assert SocialAccount.objects.get(uid='subject-test-2').user_id == portal_user.pk

    claims.update(sub='subject-test-1', email='social@example.test')
    callback('connect')
    assert SocialAccount.objects.get(uid='subject-test-1').user_id == social_user.pk

    client.post('/accounts/logout/')
    claims.update(sub='subject-test-3', email='new@example.test', iss='https://bad.example.test')
    assert callback().status_code != 302
    assert not SocialAccount.objects.filter(uid='subject-test-3').exists()
    claims.update(iss='https://accounts.google.com', email_verified=False)
    assert callback().status_code == 403
    assert not SocialAccount.objects.filter(uid='subject-test-3').exists()
    claims.update(email_verified=True, aud='wrong-client')
    assert callback().status_code != 302
    assert not SocialAccount.objects.filter(uid='subject-test-3').exists()
    claims['aud'] = 'google-test-client'
    issued_at = claims.pop('iat')
    assert callback().status_code != 302
    claims['iat'] = issued_at
    claims['azp'] = 'wrong-client'
    assert callback().status_code != 302
    claims.pop('azp')
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert callback().status_code != 302
    assert not SocialAccount.objects.filter(uid='subject-test-3').exists()



def test_google_canceled_consent_and_invalid_callback_do_not_authenticate(client, monkeypatch):
    from urllib.parse import parse_qs, urlsplit
    from allauth.socialaccount.models import SocialAccount
    provider = dict(settings.SOCIALACCOUNT_PROVIDERS['google'])
    provider['APP'] = {'client_id': 'test-client', 'secret': 'test-secret'}
    monkeypatch.setattr(settings, 'SOCIALACCOUNT_PROVIDERS', {'google': provider})
    start = client.post('/accounts/google/login/', {'process': 'login'})
    state = parse_qs(urlsplit(start.url).query)['state'][0]
    with patch('allauth.socialaccount.providers.google.views.GoogleOAuth2Adapter.get_access_token_data', side_effect=AssertionError('Unexpected token exchange')):
        cancelled = client.get('/accounts/google/login/callback/', {'error': 'access_denied', 'state': state})
        assert cancelled.status_code != 500
        invalid = client.get('/accounts/google/login/callback/', {'code': 'fake', 'state': 'invalid'})
        assert invalid.status_code != 302
        assert b'Google sign-in couldn' in invalid.content
        assert b'/accounts/login/' in invalid.content
        assert client.get('/accounts/google/login/callback/', {'code': 'fake'}).status_code != 302
    assert '_auth_user_id' not in client.session
    assert not SocialAccount.objects.exists()

def test_google_buttons_and_link_page_preserve_csrf_and_existing_login(client, portal_user, monkeypatch):
    from html import unescape
    from urllib.parse import parse_qs, urlsplit
    import re
    monkeypatch.setattr(settings, 'GOOGLE_SIGNIN_ENABLED', True)
    provider = dict(settings.SOCIALACCOUNT_PROVIDERS['google'])
    provider['APP'] = {'client_id': 'test-client', 'secret': 'test-secret'}
    monkeypatch.setattr(settings, 'SOCIALACCOUNT_PROVIDERS', {'google': provider})
    for path in ('/accounts/login/', '/accounts/signup/'):
        response = client.get(path, {'next': '/workbench/'})
        assert response.status_code == 200
        assert b'Continue with Google' in response.content
        assert b'/accounts/google/login/' in response.content
        assert b'csrfmiddlewaretoken' in response.content
        action = unescape(re.search(r'<form[^>]+action="([^"]*google/login/[^"]*)"', response.content.decode()).group(1))
        params = parse_qs(urlsplit(action).query)
        assert params.get('process') == ['login'] and params.get('next') == ['/workbench/']
    assert client.get('/accounts/link-google/').status_code == 302
    client.force_login(portal_user)
    response = client.get('/accounts/link-google/')
    assert response.status_code == 200 and b'Connect Google' in response.content
    assert b'process=connect' in response.content


@pytest.mark.parametrize("username,password1,password2", [
    ("bad name", "Portal-check-7!aQ", "Portal-check-7!aQ"),
    ("new-builder", "Portal-check-7!aQ", "mismatch"),
    ("new-builder", "12345678", "12345678"),
    ("portal-owner", "Portal-check-7!aQ", "Portal-check-7!aQ"),
])
def test_invalid_signup(client, portal_user, username, password1, password2):
    from django.contrib.auth import get_user_model
    response = client.post("/accounts/signup/", dict(username=username, email='new@example.test', password1=password1, password2=password2))
    assert response.status_code == 200
    assert b"errorlist" in response.content
    assert get_user_model().objects.count() == 1
    assert "_auth_user_id" not in client.session


def test_login_and_post_only_logout(client, portal_user):
    assert client.get("/accounts/login/").status_code == 200
    response = client.post("/accounts/login/", {"username": portal_user.username, "password": "wrong"})
    assert response.status_code == 200 and b"errorlist" in response.content
    assert "_auth_user_id" not in client.session
    response = client.post("/accounts/login/", {"username": portal_user.username, "password": "Portal-check-9!bR"})
    assert response.status_code == 302 and response.url == "/workbench/"
    assert client.session["_auth_user_id"] == str(portal_user.pk)
    for method in (client.get, client.head, client.put, client.delete):
        assert method("/accounts/logout/").status_code == 405
        assert "_auth_user_id" in client.session
    logout = client.post("/accounts/logout/")
    assert logout.status_code == 302 and logout.url == "/"
    assert "_auth_user_id" not in client.session


def test_email_login_rejects_ambiguous_existing_addresses(client, portal_user):
    from django.contrib.auth import get_user_model
    portal_user.email = 'shared@example.test'
    portal_user.save(update_fields=['email'])
    get_user_model().objects.create_user(username='another-user', email='shared@example.test', password='Other-check-9!bR')
    response = client.post('/accounts/login/', {'username': 'shared@example.test', 'password': 'Portal-check-9!bR'})
    assert response.status_code == 200 and '_auth_user_id' not in client.session
    response = client.post('/accounts/login/', {'username': portal_user.username, 'password': 'Portal-check-9!bR'})
    assert response.status_code == 302 and client.session['_auth_user_id'] == str(portal_user.pk)


@pytest.mark.parametrize('route', ['/accounts/login/', '/accounts/signup/'])
def test_auth_throttle_direct_peer_and_expiry(client, monkeypatch, route):
    from datetime import timedelta
    from django.utils import timezone
    from web.models import AuthenticationWindow

    monkeypatch.setattr(settings, 'APPFORGE_AUTH_ATTEMPTS', 2)
    monkeypatch.setattr(settings, 'APPFORGE_AUTH_WINDOW_SECONDS', 60)
    first = {'REMOTE_ADDR': '192.0.2.1', 'HTTP_X_FORWARDED_FOR': '198.51.100.1'}
    assert client.post(route, {}, **first).status_code == 200
    assert client.post(route, {}, **first).status_code == 200
    assert client.post(route, {}, REMOTE_ADDR='192.0.2.1', HTTP_X_FORWARDED_FOR='198.51.100.2').status_code == 429
    assert client.post(route, {}, REMOTE_ADDR='192.0.2.2', HTTP_X_FORWARDED_FOR='198.51.100.1').status_code == 200
    AuthenticationWindow.objects.update(started_at=timezone.now() - timedelta(seconds=61))
    assert client.post(route, {}, **first).status_code == 200


def test_health_distinguishes_worker_and_local_resources(client, tmp_path, monkeypatch):
    from django.utils import timezone
    from web.models import WorkerHeartbeat
    monkeypatch.setattr(settings, 'MEDIA_ROOT', tmp_path)
    assert client.get('/health/live/').json() == {'status': 'ok'}
    response = client.get('/health/ready/')
    assert response.status_code == 503 and response.json()['worker'] == 'stale'
    monkeypatch.setattr('web.management.commands.run_appforge_worker.claim_next', lambda: None)
    monkeypatch.setattr('web.management.commands.run_appforge_worker.close_old_connections', lambda: None)
    call_command('run_appforge_worker', once=True)
    assert WorkerHeartbeat.objects.count() == 1
    response = client.get('/health/ready/')
    assert response.status_code == 200 and response.json() == {'status': 'ready', 'worker': 'fresh'}
    monkeypatch.setattr(settings, 'MEDIA_ROOT', tmp_path / 'missing')
    assert client.get('/health/ready/').status_code == 503


def test_build_readiness_is_private_and_explains_worker_status(client, portal_user, monkeypatch, tmp_path):
    from django.utils import timezone
    from web.models import WorkerHeartbeat

    url = '/workbench/readiness/'
    assert client.get(url).status_code == 302
    client.force_login(portal_user)
    monkeypatch.setattr(settings, 'MEDIA_ROOT', tmp_path)
    monkeypatch.setenv('GROQ_API_KEY', 'synthetic-provider-credential')
    stale = client.get(url)
    assert stale.status_code == 200 and stale['Cache-Control'] == 'private, no-store'
    assert b'The worker has not reported recently' in stale.content
    assert b'synthetic-provider-credential' not in stale.content
    WorkerHeartbeat.objects.update_or_create(pk=1, defaults={'seen_at': timezone.now()})
    assert b'can write to build storage' in client.get(url).content


def test_portal_retention_preserves_active_drafts_and_unmanaged_backups(portal_user, tmp_path, monkeypatch):
    from datetime import timedelta
    from io import StringIO
    import os
    from django.utils import timezone
    from scripts.sqlite_artifact_backup import BACKUP_MANIFEST
    from web.models import BackgroundJob, EmailSignupChallenge, GenerationRequest, SpecDraft

    monkeypatch.setattr(settings, 'BASE_DIR', tmp_path)
    now = timezone.now()
    old = now - timedelta(days=120)
    abandoned = SpecDraft.objects.create(owner=portal_user, original_prompt='synthetic prompt', state='ready')
    active = SpecDraft.objects.create(owner=portal_user, original_prompt='active test', state='ready')
    SpecDraft.objects.all().update(updated_at=old)
    BackgroundJob.objects.create(owner=portal_user, draft=active, status='interrupted', operation='prepare', revision=1)
    build = GenerationRequest.objects.create(owner=portal_user, draft=abandoned, prompt='synthetic build',
                                             status='completed', built_spec={'app_name': 'Example'})
    GenerationRequest.objects.filter(pk=build.pk).update(created_at=old)
    challenge = EmailSignupChallenge.objects.create(username='synthetic', email='test@example.test',
                                                   password_hash='synthetic hash', code_digest='synthetic digest',
                                                   expires_at=now - timedelta(days=2), last_sent_at=old)
    cache = tmp_path / '.cache/specs'
    cache.mkdir(parents=True)
    stale = cache / ('a' * 64 + '.json')
    stale.write_text('{}', encoding='utf-8')
    os.utime(stale, (old.timestamp(), old.timestamp()))
    backups = tmp_path / 'snapshots'
    managed = backups / 'old-managed'
    unmanaged = backups / 'unmanaged'
    for directory in (managed, unmanaged):
        (directory / 'artifacts').mkdir(parents=True)
        (directory / 'portal.sqlite3').touch()
    (managed / BACKUP_MANIFEST).write_text(json.dumps({
        'format': 1, 'created_at': old.isoformat(), 'artifact_root': str(tmp_path / 'prior-artifacts'),
    }), encoding='utf-8')

    report = StringIO()
    call_command('cleanup_portal_data', backup_root=backups, stdout=report)
    assert 'would expire 1 draft' in report.getvalue()
    assert stale.is_file() and managed.is_dir() and unmanaged.is_dir()
    abandoned.refresh_from_db()
    assert abandoned.original_prompt

    call_command('cleanup_portal_data', backup_root=backups, apply=True, stdout=StringIO())
    abandoned.refresh_from_db()
    active.refresh_from_db()
    build.refresh_from_db()
    assert abandoned.state == 'expired' and abandoned.original_prompt == '' and abandoned.spec is None
    assert active.state == 'ready' and active.original_prompt == 'active test'
    assert build.prompt == '' and build.built_spec is None and build.draft_id == abandoned.pk
    assert not EmailSignupChallenge.objects.filter(pk=challenge.pk).exists()
    assert not stale.exists() and not managed.exists() and unmanaged.is_dir()


def test_artifact_cleanup_dry_run_protects_recent_and_active(client, portal_user, tmp_path, monkeypatch):
    from datetime import timedelta
    from io import StringIO
    from django.utils import timezone
    from web.models import BackgroundJob, GenerationRequest, SpecDraft
    monkeypatch.setattr(settings, 'MEDIA_ROOT', tmp_path)
    monkeypatch.setattr(settings, 'APPFORGE_ARTIFACT_RETENTION_DAYS', 30)
    def attempt(status, age, token):
        draft = SpecDraft.objects.create(owner=portal_user, original_prompt='test', selected_theme='forest', client_ip='test')
        record = GenerationRequest.objects.create(owner=portal_user, draft=draft, client_ip='test', prompt='test', theme='forest', status='completed')
        job = BackgroundJob.objects.create(owner=portal_user, draft=draft, operation='build', revision=1,
                                           result=record, status=status, finished_at=timezone.now() - timedelta(days=age))
        directory = tmp_path / f'job-{job.pk}-{token * 32}'
        directory.mkdir()
        artifact = directory / 'output.zip'
        artifact.write_bytes(b'temporary')
        record.zip_path = str(artifact)
        record.save(update_fields=['zip_path'])
        return directory, record
    old, record = attempt('succeeded', 31, 'a')
    recent, _ = attempt('succeeded', 1, 'b')
    active, _ = attempt('running', 31, 'c')
    # A newer reference from any account protects an otherwise expired attempt.
    from django.contrib.auth import get_user_model
    other = get_user_model().objects.create_user(username='other-reference')
    other_draft = SpecDraft.objects.create(owner=other, original_prompt='test', selected_theme='forest', client_ip='test')
    other_record = GenerationRequest.objects.create(owner=other, draft=other_draft, client_ip='test', prompt='test',
                                                    theme='forest', status='completed', zip_path=str(old / 'output.zip'))
    BackgroundJob.objects.create(owner=other, draft=other_draft, operation='build', revision=1, result=other_record,
                                 status='succeeded', finished_at=timezone.now())
    protected = StringIO()
    call_command('cleanup_artifacts', apply=True, stdout=protected)
    assert old.exists() and old.name not in protected.getvalue()
    other_record.delete()
    # A directory link inside an attempt must never lead cleanup outside it.
    import os
    import subprocess
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'sentinel').write_text('preserve', encoding='utf-8')
    link = old / 'escape'
    if os.name == 'nt':
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(outside)],
                       capture_output=True, check=True, timeout=10)
    else:
        link.symlink_to(outside, target_is_directory=True)
    call_command('cleanup_artifacts', apply=True, stdout=StringIO())
    assert old.exists() and (outside / 'sentinel').read_text(encoding='utf-8') == 'preserve'
    if os.name == 'nt':
        link.rmdir()
    else:
        link.unlink()
    output = StringIO()
    call_command('cleanup_artifacts', stdout=output)
    assert old.exists() and old.name in output.getvalue()
    call_command('cleanup_artifacts', apply=True, stdout=StringIO())
    assert not old.exists() and recent.exists() and active.exists()
    client.force_login(portal_user)
    response = client.get(f'/download/{record.pk}/zip/')
    assert response.status_code == 410 and response.json()['error_code'] == 'ARTIFACT_MISSING'


@pytest.mark.usefixtures('logged_in')
def test_job_metrics_diagnostics_and_failure_isolation(client, web_runtime, monkeypatch):
    from io import StringIO
    from web.models import JobMeasurement
    response = _enqueue_preparation(client, {'prompt': 'Private test prompt', 'theme': 'forest'})
    job = _execute_job(client, response, web_runtime)
    measurement = JobMeasurement.objects.get(job=job)
    assert measurement.values['job_seconds'] >= 0 and measurement.values['queue_seconds'] >= 0
    assert 'Private test prompt' not in json.dumps(measurement.values)
    output = StringIO()
    call_command('appforge_diagnostics', stdout=output)
    result = json.loads(output.getvalue())
    assert result['samples'] == 1 and result['small_sample'] is True
    assert result['stages']['job_seconds']['samples'] == 1
    monkeypatch.setattr(JobMeasurement.objects, 'update_or_create', Mock(side_effect=RuntimeError('synthetic')))
    response = _enqueue_preparation(client, {'prompt': 'Second library', 'theme': 'forest'})
    assert _execute_job(client, response, web_runtime).status == 'succeeded'


@pytest.mark.parametrize("route", ["login", "signup", "logout"])
@pytest.mark.parametrize("next_url", ["https://example.org/escape", "//example.org/escape", "/\\example.org/escape", "javascript:alert(1)"])
def test_auth_rejects_unsafe_next(client, portal_user, route, next_url):
    data = {"next": next_url}
    if route == "login":
        data.update(username=portal_user.username, password="Portal-check-9!bR")
    elif route == "signup":
        data.update(username="new-builder", email='new@example.test', password1="Portal-check-7!aQ", password2="Portal-check-7!aQ")
    else:
        client.force_login(portal_user)
    response = client.post(f"/accounts/{route}/", data)
    assert response.status_code == 302
    if route == 'signup':
        from django.core import mail
        import re
        assert response.url == '/accounts/signup/verify/'
        response = client.post(response.url, {'code': re.search(r'\b\d{6}\b', mail.outbox[-1].body).group()})
    assert response.url == ("/" if route == "logout" else "/workbench/")


@pytest.mark.parametrize("route", ["login", "signup"])
def test_auth_preserves_safe_next(client, portal_user, route):
    data = {"next": "/?theme=forest"}
    if route == "login":
        data.update(username=portal_user.username, password="Portal-check-9!bR")
    else:
        data.update(username="new-builder", email='new@example.test', password1="Portal-check-7!aQ", password2="Portal-check-7!aQ")
    response = client.post(f"/accounts/{route}/", data)
    if route == 'signup':
        from django.core import mail
        import re
        assert response.url == '/accounts/signup/verify/'
        response = client.post(response.url, {'code': re.search(r'\b\d{6}\b', mail.outbox[-1].body).group()})
    assert response.status_code == 302 and response.url == "/?theme=forest"


@pytest.mark.parametrize("route", ["signup", "login", "logout"])
def test_auth_requires_csrf(portal_user, route):
    client = Client(enforce_csrf_checks=True)
    client.force_login(portal_user)
    assert client.post(f"/accounts/{route}/", {}).status_code == 403


@pytest.mark.usefixtures("logged_in")
def test_home_view_renders_successfully(client):
    response = client.get("/workbench/")
    assert response.status_code == 200
    content = response.content.decode("utf-8")
    assert "Natural Language Django CRUD Generator" in content
    assert "midnight" in content
    assert "Terminal.SQL" in content
    assert "Limit:" in content


def test_theme_preview_api(client):
    # Valid theme
    resp = client.get("/api/theme/midnight/")
    assert resp.status_code == 200
    data = resp.json()
    assert data["theme"] == "midnight"
    assert "tokens" in data
    assert "bg" in data["tokens"]

    # Invalid theme
    resp_bad = client.get("/api/theme/unknown_theme/")
    assert resp_bad.status_code == 404


@pytest.mark.usefixtures("logged_in")
def test_generate_app_empty_prompt_rejected(client):
    resp = client.post("/generate/", {"prompt": "", "theme": "midnight"})
    assert resp.status_code == 400
    data = resp.json()
    assert data["success"] is False
    assert "describe the application" in data["error"]


@pytest.mark.usefixtures("logged_in")
def test_generate_app_invalid_theme_rejected(client):
    resp = client.post("/generate/", {"prompt": "A simple library catalog", "theme": "invalid_theme"})
    assert resp.status_code == 400
    data = resp.json()
    assert data["success"] is False
    assert "Invalid theme" in data["error"]


@pytest.mark.usefixtures("logged_in")
def test_sql_terminal_view(client):
    resp = client.get("/sql/")
    assert resp.status_code == 200
    content = resp.content.decode("utf-8")
    assert "Terminal.SQL Assistant" in content
    assert "sql-terminal://sqlite3" in content


@pytest.mark.usefixtures("logged_in")
def test_generate_app_and_download_flow(client, tmp_path, monkeypatch, web_runtime):
    """Enqueue preparation and build, then verify both owned artifacts."""
    from web.jobs import claim_next
    from web.job_worker import run_claimed
    from web.models import BackgroundJob, GenerationRequest
    monkeypatch.setattr(settings, 'MEDIA_ROOT', tmp_path)
    prompt = "A simple library management system for books and authors."
    response = client.post("/generate/", json.dumps({"prompt": prompt, "theme": "forest"}),
                           content_type="application/json", HTTP_IDEMPOTENCY_KEY="1" * 32)
    assert response.status_code == 202
    assert client.get(response.json()['status_url']).json()['status'] == 'queued'
    web_runtime.spec_generator.assert_not_called()
    prepare = claim_next()
    assert run_claimed(prepare, provider=web_runtime.spec_generator, output_root=tmp_path)
    draft = prepare.draft
    draft.refresh_from_db()
    assert draft.selected_theme == 'forest' and draft.spec['entities']
    build = client.post(f'/drafts/{draft.pk}/build/', {'revision': draft.revision})
    assert build.status_code == 202
    job = claim_next()
    assert run_claimed(job, output_root=tmp_path)
    job.refresh_from_db()
    record = GenerationRequest.objects.get(pk=job.result_id)
    assert record.owner_id == int(client.session['_auth_user_id']) and record.theme == 'forest'
    for output in (record.zip_path, record.pdf_path):
        assert pathlib.Path(output).resolve().is_relative_to(tmp_path)
        assert pathlib.Path(output).is_file()
    web_runtime.spec_generator.assert_called_once_with(prompt=prompt, theme='forest')
    for kind, content_type, signature in [('zip', 'application/zip', b'PK'), ('pdf', 'application/pdf', b'%PDF')]:
        download = client.get(f'/download/{record.pk}/{kind}/')
        assert download.status_code == 200 and download['Content-Type'] == content_type
        assert 'attachment' in download['Content-Disposition'] and download['Cache-Control'] == 'private, no-store'
        assert b''.join(download.streaming_content).startswith(signature)
    assert client.get('/download/999999/zip/').status_code == 404


@pytest.mark.usefixtures("logged_in")
def test_daily_rate_limiting(client, monkeypatch, web_runtime, tmp_path):
    """Each completed queued build counts towards the existing IP limit."""
    from web import rate_limit
    from web.jobs import claim_next
    from web.job_worker import run_claimed
    monkeypatch.setattr(rate_limit.settings, 'APPFORGE_IP_DAILY_LIMIT', 2)
    for index, (prompt, theme) in enumerate([('Library for books', 'midnight'), ('Gym fitness center', 'ocean')], 1):
        response = client.post('/generate/', {'prompt': prompt, 'theme': theme}, HTTP_IDEMPOTENCY_KEY=str(index) * 32)
        assert response.status_code == 202
        prepare = claim_next()
        assert run_claimed(prepare, provider=web_runtime.spec_generator, output_root=tmp_path)
        draft = prepare.draft
        draft.refresh_from_db()
        assert client.post(f'/drafts/{draft.pk}/build/', {'revision': draft.revision}).status_code == 202
        assert run_claimed(claim_next(), output_root=tmp_path)
    response = client.post('/generate/', {'prompt': 'Clinic appointments', 'theme': 'forest'}, HTTP_IDEMPOTENCY_KEY='3' * 32)
    assert response.status_code == 429
    assert response.json()['success'] is False and 'Daily limit reached' in response.json()['error']


@pytest.fixture
def lightweight_build(monkeypatch):
    from web import views
    def render(*, spec, output_dir, base_dir):
        output_dir.mkdir(parents=True)
    def package(*, spec, project_dir, out_dir):
        paths = {"zip_path": out_dir / (spec.app_name + ".zip"),
                 "pdf_path": out_dir / (spec.app_name + ".pdf")}
        for path in paths.values():
            path.write_bytes(spec.theme.encode())
        return paths
    monkeypatch.setattr(views, "generate_project", render)
    monkeypatch.setattr(views, "build_package", package)
    return package


@pytest.mark.usefixtures("logged_in")
def test_frozen_time_packages_are_unique_and_failure_cleanup_is_owned(client, monkeypatch, web_runtime, tmp_path):
    from web.jobs import claim_next
    import web.job_worker as worker
    paths = []
    def prepare(theme, key):
        response = client.post('/generate/', {'prompt': 'Library', 'theme': theme}, HTTP_IDEMPOTENCY_KEY=key * 32)
        assert response.status_code == 202
        job = claim_next()
        assert worker.run_claimed(job, provider=web_runtime.spec_generator, output_root=tmp_path)
        draft = job.draft
        draft.refresh_from_db()
        assert client.post(f'/drafts/{draft.pk}/build/', {'revision': draft.revision}).status_code == 202
        return claim_next()
    for theme, key in [('forest', '1'), ('ocean', '2')]:
        job = prepare(theme, key)
        assert worker.run_claimed(job, output_root=tmp_path)
        job.refresh_from_db()
        paths.append((pathlib.Path(job.result.zip_path), pathlib.Path(job.result.pdf_path)))
    assert paths[0][0].parent != paths[1][0].parent
    before = {path: path.read_bytes() for pair in paths for path in pair}
    failed = prepare('forest', '3')
    def fail_package(*args, **kwargs):
        raise OSError('SYNTHETIC_INTERNAL_MARKER')
    monkeypatch.setattr(worker, 'build_package', fail_package)
    assert not worker.run_claimed(failed, output_root=tmp_path)
    assert all(path.read_bytes() == contents for path, contents in before.items())
    assert failed.claim_token not in str(paths[0][0].parent)


@pytest.mark.parametrize("stage", ["spec", "unexpected", "render", "package", "allocation", "record"])
@pytest.mark.usefixtures("logged_in")
def test_internal_errors_are_safe_in_responses_logs_and_records(client, monkeypatch, caplog, web_runtime, tmp_path, stage):
    from web import views
    import web.job_worker as worker
    from web.jobs import claim_next
    from web.models import BackgroundJob, GenerationRequest
    marker = "SYNTHETIC_INTERNAL_MARKER"
    response = client.post('/generate/', {'prompt': 'Library', 'theme': 'forest'}, HTTP_IDEMPOTENCY_KEY='9' * 32)
    assert response.status_code == 202 and marker not in response.content.decode()
    job = claim_next()
    if stage in {'spec', 'unexpected'}:
        exception = views.SpecError(marker) if stage == 'spec' else RuntimeError(marker)
        provider = Mock(side_effect=exception)
        assert not worker.run_claimed(job, provider=provider, output_root=tmp_path)
        failure_status = client.get(response.json()['status_url'])
        assert failure_status.json()['status'] == 'failed'
    else:
        assert worker.run_claimed(job, provider=web_runtime.spec_generator, output_root=tmp_path)
        draft = job.draft
        draft.refresh_from_db()
        if stage == 'record':
            monkeypatch.setattr(GenerationRequest.objects, 'create', Mock(side_effect=RuntimeError(marker)))
        response = client.post(f'/drafts/{draft.pk}/build/', {'revision': draft.revision})
        if stage == 'record':
            assert response.status_code == 500
        else:
            assert response.status_code == 202
            job = claim_next()
            if stage in {'render', 'package'}:
                monkeypatch.setattr(worker, 'generate_project' if stage == 'render' else 'build_package', Mock(side_effect=OSError(marker)))
            else:
                original_mkdir = pathlib.Path.mkdir
                def fail_attempt(path, *args, **kwargs):
                    if path.name.startswith('job-'):
                        raise OSError(marker)
                    return original_mkdir(path, *args, **kwargs)
                monkeypatch.setattr(pathlib.Path, 'mkdir', fail_attempt)
            assert not worker.run_claimed(job, output_root=tmp_path)
            assert client.get(response.json()['status_url']).json()['status'] == 'failed'
    assert marker not in response.content.decode() and marker not in caplog.text
    assert all(marker not in record.error_message for record in GenerationRequest.objects.all())
    assert all(record.owner_id == int(client.session['_auth_user_id']) for record in GenerationRequest.objects.all())
    assert all(marker not in job.error_code for job in BackgroundJob.objects.all())


@pytest.mark.usefixtures("logged_in")
def test_safe_input_error_uses_allowlisted_message(client, monkeypatch, web_runtime):
    from generator.llm import SpecError
    response = client.post('/generate/', {'prompt': 'x' * 8001, 'theme': 'forest'}, HTTP_IDEMPOTENCY_KEY='8' * 32)
    assert response.status_code == 400
    assert '8000 characters' in response.json()['error']
    assert 'SYNTHETIC_INTERNAL_MARKER' not in response.content.decode()
    response = _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'})
    provider = Mock(side_effect=SpecError('SYNTHETIC_INTERNAL_MARKER', public_code='unsupported_workflow'))
    job = _execute_job(client, response, web_runtime, provider=provider)
    assert job.status == 'failed' and provider.call_count == 1
    payload = client.get(response.json()['status_url']).json()
    assert payload['error_code'] == 'unsupported_workflow'
    assert 'outside this scope' in payload['message']
    assert 'SYNTHETIC_INTERNAL_MARKER' not in json.dumps(payload)


@pytest.mark.usefixtures("logged_in")
def test_download_filesystem_error_is_safe(client, monkeypatch, caplog, web_runtime):
    from web import views
    response, job = _prepare_and_build(client, {'prompt': 'Library', 'theme': 'forest'}, web_runtime)
    assert response.status_code == 202 and job.status == 'succeeded'
    download_url = f'/download/{job.result_id}/zip/'
    monkeypatch.setattr(views, 'open', Mock(side_effect=OSError('SYNTHETIC_INTERNAL_MARKER')), raising=False)
    response = client.get(download_url)
    assert response.status_code == 500
    assert response.json()['error_code'] == 'ARTIFACT_UNAVAILABLE'
    assert 'SYNTHETIC_INTERNAL_MARKER' not in response.content.decode() + caplog.text


@pytest.mark.parametrize("source,tokens,complete,expected,status", [
    ("groq", 18, True, 18, "complete"), ("groq", 11, False, 11, "partial"),
    ("groq", None, False, None, "unknown"), ("groq", 0, True, 0, "complete"),
    ("blueprint", None, None, 0, "complete"), ("cache", None, None, 0, "complete"),
])
@pytest.mark.usefixtures("logged_in")
def test_usage_status_reaches_portal_json(client, monkeypatch, web_runtime, source, tokens, complete, expected, status):
    from web import views
    def spec(**kwargs):
        result, info = web_runtime.spec_generator(**kwargs)
        info.update(source=source, total_tokens=tokens, usage_complete=complete)
        return result, info
    response = _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'})
    assert response.status_code == 202
    web_runtime.spec_generator.assert_not_called()
    job = _execute_job(client, response, web_runtime, provider=spec)
    assert job.status == 'succeeded'
    payload = client.get(response.json()['status_url']).json()
    assert payload['tokens'] == expected and payload['token_accounting'] == status
    build = client.post(f'/drafts/{job.draft_id}/build/', {'revision': job.revision})
    built = _execute_job(client, build, web_runtime)
    assert built.status == 'succeeded'
    payload = client.get(build.json()['status_url']).json()
    assert payload['tokens'] == expected and payload['token_accounting'] == status
    page = client.get(payload['next_url']).content.decode()
    displayed = 'Unknown' if status == 'unknown' else f'{expected} or more' if status == 'partial' else str(expected)
    assert f'Provider tokens:' in page and displayed in page
    assert web_runtime.spec_generator.call_count == 1



@pytest.mark.usefixtures("logged_in")
def test_forwarded_headers_cannot_reset_ip_allowance(client, monkeypatch, web_runtime):
    from web import rate_limit
    monkeypatch.setattr(rate_limit.settings, "APPFORGE_IP_DAILY_LIMIT", 1)
    data = {"prompt": "Library", "theme": "forest"}
    first, job = _prepare_and_build(client, data, web_runtime, HTTP_X_FORWARDED_FOR="192.0.2.1")
    assert first.status_code == 202 and job.status == 'succeeded'
    assert _enqueue_preparation(client, data, HTTP_X_FORWARDED_FOR="192.0.2.1").status_code == 429
    assert _enqueue_preparation(client, data, HTTP_X_FORWARDED_FOR="192.0.2.2").status_code == 429


def test_client_busy_error_and_usage_behavior_without_browser():
    import shutil
    import subprocess
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js unavailable for offline client behavior checks")
    result = subprocess.run([node, str(_ROOT / "tests" / "web_client_checks.js"),
                             str(_ROOT / "web" / "static" / "web" / "js" / "app.js")],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["scenarios"] == 18


def test_terminal_confirmation_client_visibility():
    import re
    import shutil
    import subprocess

    css = (_ROOT / "web/static/web/css/web.css").read_text(encoding="utf-8")
    assert re.search(r"\.sql-confirmation-bar\[hidden\]\s*\{\s*display:\s*none\s*;?\s*\}", css)
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js unavailable for offline client behavior checks")
    result = subprocess.run([node, str(_ROOT / "tests/terminal_client_checks.js"),
                             str(_ROOT / "web/static/web/js/terminal.js")],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr


def test_anonymous_generation_never_runs_pipeline(client, web_runtime, monkeypatch):
    from web import views
    from web.models import GenerationRequest
    render = Mock(side_effect=AssertionError("Anonymous generation reached rendering"))
    monkeypatch.setattr(views, "generate_project", render)
    response = client.post("/generate/", {"prompt": "Library", "theme": "forest"})
    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTHENTICATION_REQUIRED"
    assert response.json()["login_url"] == "/accounts/login/?next=%2Fworkbench%2F"
    web_runtime.spec_generator.assert_not_called()
    render.assert_not_called()
    assert GenerationRequest.objects.count() == 0


def test_expired_session_requires_login(client, portal_user, web_runtime):
    client.force_login(portal_user)
    client.session.flush()
    response = client.post("/generate/", {"prompt": "Library", "theme": "forest"})
    assert response.status_code == 401
    assert "session has expired" in response.json()["error"]
    web_runtime.spec_generator.assert_not_called()


def test_generation_csrf_protection(portal_user, web_runtime):
    client = Client(enforce_csrf_checks=True)
    client.force_login(portal_user)
    assert client.post('/generate/', {'prompt': 'Library'}).status_code == 403
    web_runtime.spec_generator.assert_not_called()
    assert client.get('/workbench/').status_code == 200
    response = _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'},
                                   HTTP_X_CSRFTOKEN=client.cookies['csrftoken'].value)
    assert response.status_code == 202
    web_runtime.spec_generator.assert_not_called()
    prep = _execute_job(client, response, web_runtime)
    assert client.post(f'/drafts/{prep.draft_id}/build/', {'revision': prep.revision}).status_code == 403
    build = client.post(f'/drafts/{prep.draft_id}/build/', {'revision': prep.revision},
                        HTTP_X_CSRFTOKEN=client.cookies['csrftoken'].value)
    assert build.status_code == 202
    assert _execute_job(client, build, web_runtime).status == 'succeeded'


@pytest.mark.parametrize("file_type", ["zip", "pdf"])
@pytest.mark.parametrize("visitor", ["anonymous", "other", "unclaimed"])
def test_downloads_reject_nonowners(client, portal_user, tmp_path, monkeypatch, file_type, visitor):
    from django.contrib.auth import get_user_model
    from web import views
    from web.models import GenerationRequest
    artifact = tmp_path / f"private.{file_type}"
    artifact.write_bytes(b"private artifact")
    record = GenerationRequest.objects.create(
        owner=None if visitor == "unclaimed" else portal_user, client_ip="127.0.0.1",
        prompt="Library", theme="forest", status="completed",
        zip_path=str(artifact), pdf_path=str(artifact),
    )
    if visitor == "other":
        client.force_login(get_user_model().objects.create_user(username="other-builder"))
    elif visitor == "unclaimed":
        client.force_login(portal_user)
    open_file = Mock(side_effect=AssertionError("Unauthorized file opened"))
    monkeypatch.setattr(views, "open", open_file, raising=False)
    response = client.get(f"/download/{record.pk}/{file_type}/")
    assert response.status_code == (302 if visitor == "anonymous" else 404)
    if visitor == "anonymous":
        assert response.url == f"/accounts/login/?next=/download/{record.pk}/{file_type}/"
    open_file.assert_not_called()


@pytest.mark.usefixtures("logged_in")
def test_direct_artifact_urls_are_not_public(client, web_runtime):
    from web.models import GenerationRequest
    response, job = _prepare_and_build(client, {"prompt": "Library", "theme": "forest"}, web_runtime)
    assert response.status_code == 202 and job.status == 'succeeded'
    record = GenerationRequest.objects.get(pk=job.result_id)
    for output in (record.zip_path, record.pdf_path):
        relative = pathlib.Path(output).relative_to(settings.MEDIA_ROOT).as_posix()
        for visitor in (client, Client()):
            assert visitor.get("/media/" + relative).status_code == 404
            assert visitor.get("/generated_output/" + relative).status_code == 404
            assert visitor.get("/static/" + relative).status_code == 404
    assert client.get(f"/download/{record.pk}/html/").status_code == 404


@pytest.mark.parametrize("username", ["builder-one", "builder-two"])
def test_success_and_recorded_failure_use_request_owner(client, monkeypatch, web_runtime, username):
    from django.contrib.auth import get_user_model
    import web.job_worker as worker
    from web.models import GenerationRequest
    user = get_user_model().objects.create_user(username=username)
    client.force_login(user)
    response, success = _prepare_and_build(client, {'prompt': 'Library', 'theme': 'forest'}, web_runtime)
    assert response.status_code == 202 and success.status == 'succeeded'
    assert success.result.owner_id == user.pk
    monkeypatch.setattr(worker, 'build_package', Mock(side_effect=OSError('SYNTHETIC_INTERNAL_MARKER')))
    response, failed = _prepare_and_build(client, {'prompt': 'Library', 'theme': 'forest'}, web_runtime)
    assert response.status_code == 202 and failed.status == 'failed'
    record = GenerationRequest.objects.get(pk=failed.result_id)
    assert record.owner_id == user.pk and record.status == 'failed'
    assert record.error_message == 'PROJECT_BUILD_FAILED'


def test_owner_migration_preserves_unclaimed_legacy_records(web_runtime):
    """Apply real migration history to a separate, disposable SQLite database."""
    from copy import deepcopy
    from django.db.migrations.executor import MigrationExecutor

    alias = "ownership_upgrade"
    config = deepcopy(connections.databases["default"])
    config["NAME"] = web_runtime.root / "ownership-upgrade.sqlite3"
    connections.databases[alias] = config
    connection = connections[alias]
    try:
        executor = MigrationExecutor(connection)
        previous = [node for node in executor.loader.graph.leaf_nodes() if node[0] != "web"]
        previous.append(("web", "0001_initial"))
        executor.migrate(previous)
        old_apps = executor.loader.project_state(previous).apps
        old_model = old_apps.get_model("web", "GenerationRequest")
        old_user = old_apps.get_model(settings.AUTH_USER_MODEL)
        old_user.objects.using(alias).create(username="already-existing-account")
        record = old_model.objects.using(alias).create(
            client_ip="192.0.2.1", prompt="Legacy library", theme="forest", status="completed",
            app_name="LegacyLibrary", zip_path="legacy/project.zip", pdf_path="legacy/guide.pdf",
        )
        original = old_model.objects.using(alias).values().get(pk=record.pk)
        executor = MigrationExecutor(connection)
        targets = executor.loader.graph.leaf_nodes()
        executor.migrate(targets)
        new_model = executor.loader.project_state(targets).apps.get_model("web", "GenerationRequest")
        upgraded = new_model.objects.using(alias).values().get(pk=record.pk)
        assert upgraded.pop("owner_id") is None
        assert upgraded.pop("draft_id") is None
        assert upgraded.pop("draft_revision") is None
        assert upgraded.pop("built_spec") is None
        assert upgraded == original
        assert new_model.objects.using(alias).count() == 1
    finally:
        connection.close()
        del connections[alias]
        del connections.databases[alias]


def test_model_matches_migration_history():
    call_command("makemigrations", "web", check=True, dry_run=True, verbosity=0)


@pytest.mark.usefixtures('logged_in')
def test_clinic_requirement_survives_edit_and_tampered_saved_revision(client, owned_draft, web_runtime):
    from generator.access_requirements import CLINIC_ACCESS
    from generator.engine import load_blueprints
    from test_clinic_access_requirements import renamed_clinic
    from web.models import SpecDraft
    owned_draft.original_prompt = 'Schedule consultations'
    owned_draft.access_requirements = [CLINIC_ACCESS]
    owned_draft.spec = load_blueprints()['clinic'].spec.model_dump(mode='json')
    owned_draft.save(update_fields=['original_prompt', 'access_requirements', 'spec'])
    url = f'/drafts/{owned_draft.pk}/'
    result = client.post(url, {'revision': owned_draft.revision, 'spec_json': json.dumps(renamed_clinic())})
    assert result.status_code == 400
    assert b'administrator-assigned' in result.content
    owned_draft.refresh_from_db()
    assert owned_draft.revision == 1 and owned_draft.access_requirements == [CLINIC_ACCESS]
    SpecDraft.objects.filter(pk=owned_draft.pk).update(spec=renamed_clinic())
    page = client.get(url)
    assert page.status_code == 200 and b'administrator-assigned' in page.content
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert response.status_code == 409 and response.json()['error_code'] == 'PATIENT_ACCESS_REQUIRED'


@pytest.mark.usefixtures('logged_in')
def test_legacy_clinic_prompt_blocks_unscoped_saved_spec(client, owned_draft, web_runtime):
    from test_clinic_access_requirements import renamed_clinic
    owned_draft.original_prompt = 'Create a clinic workflow'
    owned_draft.access_requirements = []
    owned_draft.spec = renamed_clinic()
    owned_draft.save(update_fields=['original_prompt', 'access_requirements', 'spec'])
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert response.status_code == 409 and response.json()['error_code'] == 'PATIENT_ACCESS_REQUIRED'


@pytest.mark.usefixtures('logged_in')
def test_pre_provenance_draft_requires_new_preparation(client, owned_draft, web_runtime):
    owned_draft.access_requirements = None
    owned_draft.save(update_fields=['access_requirements'])
    page = client.get(f'/drafts/{owned_draft.pk}/')
    assert page.status_code == 200 and b'Prepare a new draft' in page.content
    assert b'This draft stays in History' in page.content
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert response.status_code == 409
    assert 'predates access provenance' in response.json()['error']


@pytest.mark.usefixtures('logged_in')
def test_revision_recalculates_coverage_and_forbids_security_waiver(client, owned_draft, web_runtime):
    from test_requirements import spec as review_spec
    from web.requirements import draft_requirements
    owned_draft.original_prompt = 'Order requires shelf_code. Employees cannot delete orders.'
    owned_draft.spec = review_spec().model_dump(mode='json')
    owned_draft.save(update_fields=['original_prompt', 'spec'])
    rows = draft_requirements(owned_draft)
    assert rows[0]['status'] == 'represented' and rows[0]['revision'] == 1
    assert 'No runtime check' in rows[0]['evidence']
    security = next(row for row in rows if row['category'] == 'permission')
    url = f'/drafts/{owned_draft.pk}/'
    denied = client.post(url, {'revision': 1, 'action': 'resolve_requirement',
                               'requirement_id': security['id'], 'decision': 'superseded'})
    assert denied.status_code == 400
    changed = review_spec().model_dump(mode='json')
    changed['entities'][0]['fields'][0]['required'] = False
    assert client.post(url, {'revision': 1, 'spec_json': json.dumps(changed)}).status_code == 302
    owned_draft.refresh_from_db()
    rows = draft_requirements(owned_draft)
    assert rows[0]['status'] == 'missing' and rows[0]['revision'] == 2
    assert client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': 2}).status_code == 409


@pytest.mark.usefixtures('logged_in')
def test_worker_rechecks_requirements_after_build_is_queued(client, owned_draft, web_runtime, monkeypatch):
    import web.job_worker as worker
    from test_requirements import spec as review_spec
    from web.models import SpecDraft
    owned_draft.original_prompt = 'Order requires shelf_code.'
    owned_draft.spec = review_spec().model_dump(mode='json')
    owned_draft.save(update_fields=['original_prompt', 'spec'])
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert response.status_code == 202
    changed = review_spec().model_dump(mode='json')
    changed['entities'][0]['fields'][0]['required'] = False
    SpecDraft.objects.filter(pk=owned_draft.pk).update(spec=changed)
    render = Mock()
    monkeypatch.setattr(worker, 'generate_project', render)
    job = _execute_job(client, response, web_runtime)
    assert job.status == 'failed' and job.error_code == 'REQUIREMENTS_UNRESOLVED'
    render.assert_not_called()


@pytest.mark.usefixtures('logged_in')
def test_executed_evidence_is_bound_to_saved_revision_and_spec(client, owned_draft, web_runtime, monkeypatch, tmp_path):
    from test_requirements import spec as review_spec
    from web.models import RequirementEvidence, SpecDraft
    from web.requirements import draft_requirements
    import web.job_worker as worker
    owned_draft.original_prompt = 'Order requires shelf_code.'
    owned_draft.spec = review_spec().model_dump(mode='json')
    owned_draft.save(update_fields=['original_prompt', 'spec'])
    assert draft_requirements(owned_draft)[0]['status'] == 'represented'
    zip_path, pdf_path = tmp_path/'app.zip', tmp_path/'guide.pdf'
    zip_path.write_bytes(b'synthetic zip'); pdf_path.write_bytes(b'synthetic pdf')
    monkeypatch.setattr(worker, 'build_package', lambda *args: {'zip_path': zip_path, 'pdf_path': pdf_path})
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert response.status_code == 202
    job = _execute_job(client, response, web_runtime)
    assert job.status == 'succeeded'
    owned_draft.refresh_from_db()
    record = RequirementEvidence.objects.get(draft=owned_draft)
    row = draft_requirements(owned_draft)[0]
    assert row['status'] == 'verified' and record.outcome == 'passed'
    assert record.revision == owned_draft.revision and record.spec_hash in row['evidence']
    assert 'superuser' in row['evidence'] and 'other inputs and role restrictions' in row['evidence']
    import web.requirement_evidence as evidence_module
    with monkeypatch.context() as patch_runtime:
        patch_runtime.setattr(evidence_module, 'runtime_hash', lambda: 'changed-runtime')
        assert draft_requirements(owned_draft)[0]['status'] == 'represented'
    from django.contrib.auth import get_user_model
    other = get_user_model().objects.create_user(username='evidence-other')
    outsider = Client(); outsider.force_login(other)
    assert outsider.get(f'/drafts/{owned_draft.pk}/').status_code == 404
    original = review_spec().model_dump(mode='json')
    tampered = review_spec().model_dump(mode='json'); tampered['app_name'] = 'TamperedExample'
    SpecDraft.objects.filter(pk=owned_draft.pk).update(spec=tampered)
    owned_draft.refresh_from_db()
    assert draft_requirements(owned_draft)[0]['status'] == 'represented'
    SpecDraft.objects.filter(pk=owned_draft.pk).update(spec=original)
    owned_draft.refresh_from_db()
    # A saved edit invalidates prior evidence even if the change is unrelated.
    changed = review_spec().model_dump(mode='json')
    changed['app_name'] = 'RevisedExample'
    assert client.post(f'/drafts/{owned_draft.pk}/', {'revision': owned_draft.revision,
                       'spec_json': json.dumps(changed)}).status_code == 302
    owned_draft.refresh_from_db()
    stale = draft_requirements(owned_draft)[0]
    assert stale['status'] == 'represented'
    assert 'does not apply to the current revision or inputs' in stale['evidence']
    assert RequirementEvidence.objects.filter(pk=record.pk).exists()


@pytest.mark.usefixtures('logged_in')
def test_failed_or_unknown_check_never_verifies_requirement(client, owned_draft):
    from test_requirements import spec as review_spec
    from web.models import RequirementEvidence
    from web.requirements import draft_requirements
    from web.requirement_evidence import CHECK_ID, SCOPE, input_hash, spec_hash
    spec = review_spec()
    owned_draft.original_prompt = 'Order requires shelf_code.'
    owned_draft.spec = spec.model_dump(mode='json')
    owned_draft.save(update_fields=['original_prompt', 'spec'])
    row = draft_requirements(owned_draft)[0]
    item = RequirementEvidence.objects.create(draft=owned_draft, revision=owned_draft.revision,
        input_hash=input_hash(owned_draft, spec), spec_hash=spec_hash(spec), requirement_id=row['id'],
        check_id=CHECK_ID, scope=SCOPE, outcome='failed')
    row = draft_requirements(owned_draft)[0]
    assert row['status'] == 'represented' and 'Result: failed' in row['evidence']
    item.outcome = 'passed'; item.check_id = 'unrecognized_check'; item.save(update_fields=['outcome', 'check_id'])
    assert draft_requirements(owned_draft)[0]['status'] == 'represented'
    forged = spec.model_dump(mode='json'); forged['evidence'] = {'outcome': 'passed'}
    response = client.post(f'/drafts/{owned_draft.pk}/', {'revision': owned_draft.revision,
                           'spec_json': json.dumps(forged)})
    assert response.status_code == 400 and RequirementEvidence.objects.filter(draft=owned_draft).count() == 1


@pytest.mark.usefixtures('logged_in')
def test_requirement_evidence_complete_synthetic_journey(client, web_runtime, tmp_path):
    import io
    import zipfile
    from test_requirements import spec as review_spec
    from web.models import SpecDraft
    from web.requirements import draft_requirements
    provider = Mock(return_value=(review_spec(), {'source': 'mock', 'latency': 0}))
    response = _enqueue_preparation(client, {'prompt': 'Order requires shelf_code.', 'theme': 'forest'})
    prepared = _execute_job(client, response, web_runtime, provider=provider, output_root=tmp_path/'output')
    assert prepared.status == 'succeeded'
    draft = SpecDraft.objects.get(pk=prepared.draft_id)
    url = f'/drafts/{draft.pk}/'
    assert client.get(url).status_code == 200
    assert draft_requirements(draft)[0]['status'] == 'represented'
    revised = review_spec().model_dump(mode='json'); revised['app_name'] = 'ReviewedEvidence'
    assert client.post(url, {'revision': draft.revision, 'spec_json': json.dumps(revised)}).status_code == 302
    draft.refresh_from_db()
    response = client.post(f'/drafts/{draft.pk}/build/', {'revision': draft.revision})
    built = _execute_job(client, response, web_runtime)
    assert built.status == 'succeeded' and built.result.draft_revision == draft.revision
    archive = client.get(f'/download/{built.result_id}/zip/')
    with zipfile.ZipFile(io.BytesIO(b''.join(archive.streaming_content))) as data:
        assert any(name.startswith('ReviewedEvidence/') for name in data.namelist())
    pdf = client.get(f'/download/{built.result_id}/pdf/')
    assert b''.join(pdf.streaming_content).startswith(b'%PDF')
    draft.refresh_from_db()
    assert draft_requirements(draft)[0]['status'] == 'verified'
    assert f'/drafts/{draft.pk}/'.encode() in client.get('/history/').content
    assert b'Verified by an executed check' in client.get(url).content


def test_access_provenance_migration_marks_existing_drafts_unknown(web_runtime):
    from copy import deepcopy
    from django.db.migrations.executor import MigrationExecutor
    alias = 'access_upgrade'
    config = deepcopy(connections.databases['default'])
    config['NAME'] = web_runtime.root / 'access-upgrade.sqlite3'
    connections.databases[alias] = config
    connection = connections[alias]
    try:
        executor = MigrationExecutor(connection)
        previous = [node for node in executor.loader.graph.leaf_nodes() if node[0] != 'web']
        previous.append(('web', '0013_prompt_language'))
        executor.migrate(previous)
        apps = executor.loader.project_state(previous).apps
        owner = apps.get_model(settings.AUTH_USER_MODEL).objects.using(alias).create(username='legacy-access-owner')
        draft = apps.get_model('web', 'SpecDraft').objects.using(alias).create(
            owner_id=owner.pk, original_prompt='Old request', selected_theme='forest', client_ip='test')
        executor = MigrationExecutor(connection)
        targets = executor.loader.graph.leaf_nodes()
        executor.migrate(targets)
        drafts = executor.loader.project_state(targets).apps.get_model('web', 'SpecDraft').objects.using(alias)
        assert drafts.get(pk=draft.pk).access_requirements is None
        assert drafts.create(owner_id=owner.pk, original_prompt='New request', selected_theme='forest',
                             client_ip='test').access_requirements == []
    finally:
        connection.close()
        del connections[alias]
        del connections.databases[alias]


@pytest.mark.usefixtures('logged_in')
def test_preparation_persists_routing_access_requirement_across_revision(client, web_runtime):
    from generator.access_requirements import CLINIC_ACCESS
    from generator.engine import load_blueprints
    from test_clinic_access_requirements import renamed_clinic
    spec = load_blueprints()['clinic'].spec
    provider = Mock(return_value=(spec, {'source': 'blueprint', 'latency': 0,
                                        'access_requirements': [CLINIC_ACCESS]}))
    response = _enqueue_preparation(client, {'prompt': 'Manage healthcare visits', 'theme': 'midnight'})
    job = _execute_job(client, response, web_runtime, provider=provider)
    assert job.status == 'succeeded'
    draft = job.draft
    assert draft.access_requirements == [CLINIC_ACCESS]
    saved = client.post(f'/drafts/{draft.pk}/', {'revision': draft.revision,
                        'spec_json': json.dumps(draft.spec)})
    assert saved.status_code == 302
    draft.refresh_from_db()
    assert draft.revision == 2 and draft.access_requirements == [CLINIC_ACCESS]
    rejected = client.post(f'/drafts/{draft.pk}/', {'revision': draft.revision,
                           'spec_json': json.dumps(renamed_clinic())})
    assert rejected.status_code == 400


@pytest.mark.usefixtures('logged_in')
def test_worker_rechecks_clinic_access_after_build_is_queued(client, owned_draft, web_runtime, monkeypatch):
    import web.job_worker as worker
    from generator.access_requirements import CLINIC_ACCESS
    from generator.engine import load_blueprints
    from test_clinic_access_requirements import renamed_clinic
    from web.models import SpecDraft
    owned_draft.original_prompt = 'Manage healthcare visits'
    owned_draft.access_requirements = [CLINIC_ACCESS]
    owned_draft.spec = load_blueprints()['clinic'].spec.model_dump(mode='json')
    owned_draft.save(update_fields=['original_prompt', 'access_requirements', 'spec'])
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert response.status_code == 202
    SpecDraft.objects.filter(pk=owned_draft.pk).update(spec=renamed_clinic())
    render = Mock()
    monkeypatch.setattr(worker, 'generate_project', render)
    job = _execute_job(client, response, web_runtime)
    assert job.status == 'failed' and job.error_code == 'PATIENT_ACCESS_REQUIRED'
    render.assert_not_called()


def test_ip_limit_is_shared_across_accounts(client, monkeypatch, web_runtime):
    from django.contrib.auth import get_user_model
    from web import rate_limit
    monkeypatch.setattr(rate_limit.settings, "APPFORGE_IP_DAILY_LIMIT", 1)
    data = {"prompt": "Library", "theme": "forest"}
    for username, expected in (("first-builder", 202), ("second-builder", 429)):
        user = get_user_model().objects.create_user(username=username)
        client.force_login(user)
        response, job = _prepare_and_build(client, data, web_runtime)
        assert response.status_code == expected
        if job: assert job.status == 'succeeded'
    response, job = _prepare_and_build(client, data, web_runtime, REMOTE_ADDR="192.0.2.2")
    assert response.status_code == 202 and job.status == 'succeeded'


def test_anonymous_csrf_rejection_never_generates(web_runtime):
    client = Client(enforce_csrf_checks=True)
    assert client.post("/generate/", {"prompt": "Library"}).status_code == 403
    web_runtime.spec_generator.assert_not_called()


@pytest.fixture
def owned_draft(portal_user):
    from generator.spec_schema import AppSpec
    from web.models import SpecDraft
    spec = AppSpec.model_validate({
        "app_name": "DraftLibrary", "theme": "forest", "roles": ["admin"],
        "entities": [{"name": "Book", "fields": [{"name": "title", "type": "text"}],
                      "permissions": {"admin": "crud"}}],
    })
    return SpecDraft.objects.create(owner=portal_user, original_prompt="Library with books",
                                    selected_theme="forest", spec=spec.model_dump(),
                                    state="ready", client_ip="127.0.0.1")


@pytest.mark.usefixtures('logged_in')
def test_portal_branding_and_generated_names(client, portal_user, owned_draft):
    from web.models import BackgroundJob, GenerationRequest

    job = BackgroundJob.objects.create(owner=portal_user, draft=owned_draft,
        operation='prepare', revision=owned_draft.revision)
    record = GenerationRequest.objects.create(owner=portal_user, draft=owned_draft,
        client_ip='127.0.0.1', prompt='Library', theme='forest',
        app_name='LibraryManager', status='completed')
    pages = [('/workbench/', 'Anuvadak — Django CRUD Generator'),
             ('/accounts/login/', 'Log in — Anuvadak'),
             ('/accounts/signup/', 'Sign up — Anuvadak'),
             (f'/drafts/{owned_draft.pk}/', 'Review specification — Anuvadak'),
             (f'/jobs/{job.pk}/', 'Work status — Anuvadak'),
             ('/history/', 'History — Anuvadak'),
             (f'/builds/{record.pk}/', 'Build result — Anuvadak'),
             ('/sql/', 'Terminal.SQL — Anuvadak')]
    for url, title in pages:
        response = client.get(url)
        assert response.status_code == 200
        content = response.content.decode('utf-8')
        assert f'<title>{title}</title>' in content
        assert 'aria-label="Anuvadak home"' in content
        assert '/static/web/images/anuvadak-wordmark.svg' in content
        assert '/static/web/images/anuvadak-favicon.svg' in content
        assert '/static/web/images/anuvadak-favicon-32.png' in content
        assert '/static/web/images/apple-touch-icon.png' in content
        assert 'anuvadak-symbol.png' not in content
        assert 'anuvadak-full.png' not in content
        if url in ('/accounts/login/', '/accounts/signup/'):
            assert content.count('/static/web/images/anuvadak-wordmark.svg') == 2
        assert 'Terminal.SQL' in content
    assert 'LibraryManager' in client.get(f'/builds/{record.pk}/').content.decode('utf-8')
    assert 'DraftLibrary' in client.get(f'/drafts/{owned_draft.pk}/').content.decode('utf-8')


@pytest.mark.usefixtures('logged_in')
def test_sensitive_preparation_carries_a_nonwaivable_scope_requirement(client, web_runtime, tmp_path):
    from generator.access_requirements import AccessRequirementError, SENSITIVE_ACCESS
    from generator.generate import generate_project
    from generator.spec_schema import AppSpec

    spec = {
        'app_name': 'CaseReview', 'theme': 'forest', 'roles': ['member', 'blind'],
        'entities': [{'name': 'CaseFile', 'fields': [{'name': 'title', 'type': 'text'}],
                      'permissions': {'member': 'crud', 'blind': 'ud'}}],
    }
    body = {'prompt': 'Manage a case catalog', 'theme': 'forest', 'sensitive_data': True}
    key = '5' * 32
    start = _enqueue_preparation(client, body, content_type='application/json', HTTP_IDEMPOTENCY_KEY=key)
    replay = _enqueue_preparation(client, body, content_type='application/json', HTTP_IDEMPOTENCY_KEY=key)
    assert start.json()['job_id'] == replay.json()['job_id']
    changed = _enqueue_preparation(client, {**body, 'sensitive_data': False},
                                    content_type='application/json', HTTP_IDEMPOTENCY_KEY=key)
    assert changed.status_code == 409
    job = _execute_job(client, start, web_runtime, provider=lambda **kwargs: (spec, {'source': 'blueprint'}))
    assert job.status == 'succeeded'
    draft = job.draft
    assert draft.access_requirements == [SENSITIVE_ACCESS]
    review_url = f'/drafts/{draft.pk}/'
    build_url = f'/drafts/{draft.pk}/build/'
    review = client.get(review_url)
    assert b'Missing row access rules' in review.content and b'Edit or delete requires read access' in review.content
    assert client.post(build_url, {'revision': draft.revision}).json()['error_code'] == 'REQUIREMENTS_UNRESOLVED'
    bypass = client.post(review_url, {'revision': draft.revision, 'action': 'resolve_requirement',
                                      'requirement_id': 'sensitive-record-scope', 'decision': 'superseded'})
    assert bypass.status_code == 400
    with pytest.raises(AccessRequirementError, match='CaseFile'):
        generate_project(AppSpec.model_validate(spec), tmp_path / 'project', base_dir=tmp_path,
                         access_requirements=[SENSITIVE_ACCESS])
    spec['entities'][0]['ownership'] = {'privileged_roles': []}
    saved = client.post(review_url, {'revision': draft.revision, 'spec_json': json.dumps(spec)})
    assert saved.status_code == 302
    draft.refresh_from_db()
    assert draft.access_requirements == [SENSITIVE_ACCESS]
    assert client.post(build_url, {'revision': draft.revision}).status_code == 202


@pytest.mark.usefixtures('logged_in')
def test_requirement_clarification_blocks_build_and_preserves_quota(client, owned_draft, web_runtime):
    from web.models import QuotaReservation
    from web.requirements import draft_requirements, blocks_build
    owned_draft.original_prompt = 'Remove Book.'
    owned_draft.save(update_fields=['original_prompt'])
    page = client.get(f'/drafts/{owned_draft.pk}/')
    assert page.status_code == 200 and b'Delete records' in page.content
    blocked = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert blocked.status_code == 409 and blocked.json()['error_code'] == 'REQUIREMENTS_UNRESOLVED'
    row = next(item for item in draft_requirements(owned_draft) if item['category'] == 'delete_ambiguous')
    decided = client.post(f'/drafts/{owned_draft.pk}/', {'action': 'resolve_requirement',
        'revision': owned_draft.revision, 'requirement_id': row['id'], 'decision': 'delete_records'})
    assert decided.status_code == 302
    owned_draft.refresh_from_db()
    assert owned_draft.revision == 2 and owned_draft.original_prompt == 'Remove Book.'
    assert not QuotaReservation.objects.filter(draft=owned_draft).exists()
    assert not blocks_build(draft_requirements(owned_draft))
    web_runtime.spec_generator.assert_not_called()


@pytest.mark.usefixtures('logged_in')
@pytest.mark.parametrize("prompt,category", [
    ("Provide confidentiality for parts of transcripts based on a custom policy.", "security_unrecognized"),
    ("Reject overlapping fittings for the same costume across different records.", "booking_overlap"),
])
def test_novel_unsupported_requirements_block_build_request(client, owned_draft, prompt, category):
    from web.models import QuotaReservation
    from web.requirements import draft_requirements
    owned_draft.original_prompt = prompt
    owned_draft.save(update_fields=["original_prompt"])
    row = next(row for row in draft_requirements(owned_draft) if row["category"] == category)
    assert row["status"] == "unsupported"
    page = client.get(f"/drafts/{owned_draft.pk}/")
    assert page.status_code == 200
    assert b"<h3>Unsupported (1)</h3>" in page.content
    assert b"<h3>Not automatically verified (1)</h3>" in page.content
    assert row["excerpt"].encode() in page.content
    response = client.post(f"/drafts/{owned_draft.pk}/build/", {"revision": owned_draft.revision})
    assert response.status_code == 409 and response.json()["error_code"] == "REQUIREMENTS_UNRESOLVED"
    assert not QuotaReservation.objects.filter(draft=owned_draft).exists()


@pytest.mark.usefixtures('logged_in')
def test_superseding_requires_explicit_decision_and_schema_still_valid(client, owned_draft):
    from web.requirements import draft_requirements, blocks_build
    owned_draft.original_prompt = 'Book requires shelf_code.'
    owned_draft.save(update_fields=['original_prompt'])
    page = client.get(f'/drafts/{owned_draft.pk}/')
    row = draft_requirements(owned_draft)[0]
    assert row['status'] == 'missing' and blocks_build(draft_requirements(owned_draft))
    assert client.post(f'/drafts/{owned_draft.pk}/', {'action': 'resolve_requirement', 'revision': 1,
        'requirement_id': row['id'], 'decision': 'superseded'}).status_code == 302
    owned_draft.refresh_from_db()
    assert draft_requirements(owned_draft)[0]['status'] == 'superseded'
    invalid = {'app_name': 'x', 'entities': []}
    response = client.post(f'/drafts/{owned_draft.pk}/', {'revision': owned_draft.revision, 'spec_json': json.dumps(invalid)})
    assert response.status_code == 400


@pytest.mark.parametrize("visitor,status", [("anonymous", 401), ("other", 404), ("owner", 200)])
def test_draft_review_is_owner_only(client, portal_user, owned_draft, visitor, status, web_runtime):
    from django.contrib.auth import get_user_model
    if visitor == "other":
        client.force_login(get_user_model().objects.create_user(username="draft-intruder"))
    elif visitor == "owner":
        client.force_login(portal_user)
    response = client.get(f"/drafts/{owned_draft.pk}/")
    assert response.status_code == status
    web_runtime.spec_generator.assert_not_called()
    if visitor != "owner":
        assert b"core_book" not in response.content and b"Entity relationship diagram" not in response.content
    if visitor == "owner":
        assert response["Cache-Control"] == "private, no-store"
        for text in ("DraftLibrary", "forest", "admin", "Book", "title", "crud"):
            assert text in response.content.decode()


def test_native_build_preserves_unsaved_editor(client, portal_user, owned_draft):
    from web.models import BackgroundJob
    client.force_login(portal_user)
    url = f"/drafts/{owned_draft.pk}/build/"
    form = {"revision": owned_draft.revision, "spec_json": "unsaved JSON"}
    rejected = client.post(url, form)
    assert rejected.status_code == 409
    assert _react_screen_payload(rejected)["editor"] == form["spec_json"]
    assert not BackgroundJob.objects.filter(draft=owned_draft).exists()
    form["spec_json"] = json.dumps(owned_draft.spec, indent=2).replace("\n", "\r\n")
    queued = client.post(url, form)
    job = BackgroundJob.objects.get(draft=owned_draft)
    assert queued.status_code == 302 and queued.url == f"/jobs/{job.pk}/"


def test_draft_review_escapes_content(client, portal_user, owned_draft):
    owned_draft.original_prompt = '<script>alert("prompt")</script>'
    owned_draft.save()
    client.force_login(portal_user)
    content = client.get(f"/drafts/{owned_draft.pk}/").content.decode()
    assert "<script>alert" not in content
    assert "&lt;script&gt;" in content


@pytest.mark.usefixtures("logged_in")
def test_database_design_review_uses_only_saved_revision(client, owned_draft, web_runtime, monkeypatch):
    from copy import deepcopy
    from web import views
    from generator import generate
    codegen = Mock(side_effect=AssertionError("Review must not generate code"))
    packaging = Mock(side_effect=AssertionError("Review must not package"))
    migrations = Mock(side_effect=AssertionError("Review must not migrate"))
    monkeypatch.setattr(views, "generate_project", codegen)
    monkeypatch.setattr(views, "build_package", packaging)
    monkeypatch.setattr(generate, "_run_makemigrations", migrations)
    url = f"/drafts/{owned_draft.pk}/"
    assert views.describe_design(owned_draft.spec)["tables"][0]["name"] == "core_book"
    initial = client.get(url)
    assert initial.status_code == 200
    assert b"core_book" in initial.content
    assert b"Entity relationship diagram" in initial.content
    assert b"Relationship" in initial.content

    edited = deepcopy(owned_draft.spec)
    edited["entities"].append({"name": "Author", "fields": [{"name": "name", "type": "text"}],
                               "permissions": {"admin": "crud"}})
    edited["entities"][0]["fields"].append({"name": "author", "type": "foreignkey", "to": "Author"})
    assert client.post(url, {"spec_json": json.dumps(edited), "revision": 1}).status_code == 302
    saved = client.get(url)
    saved_svg = saved.content.split(b'<svg class="design-diagram"', 1)[1].split(b"</svg>", 1)[0]
    assert b"saved revision 2" in saved.content and b"0..1" in saved_svg
    assert b"core_author" in saved.content and b"author_id" in saved.content

    invalid = deepcopy(edited)
    invalid["entities"][0]["fields"][-1]["to"] = "Missing"
    response = client.post(url, {"spec_json": json.dumps(invalid), "revision": 2})
    assert response.status_code == 400
    assert response.content.split(b'<svg class="design-diagram"', 1)[1].split(b"</svg>", 1)[0] == saved_svg
    payload = _react_screen_payload(response)
    assert json.loads(payload["saved_editor"]) == payload["spec"]
    assert json.loads(payload["editor"]) == invalid
    assert b"Missing" in response.content
    assert "foreign key must reference" in response.content.decode().lower()
    stale = client.post(url, {"spec_json": json.dumps(invalid), "revision": 1})
    assert stale.status_code == 409
    assert stale.content.split(b'<svg class="design-diagram"', 1)[1].split(b"</svg>", 1)[0] == saved_svg
    owned_draft.refresh_from_db()
    assert owned_draft.revision == 2 and owned_draft.spec["entities"][1]["name"] == "Author"
    web_runtime.spec_generator.assert_not_called()
    codegen.assert_not_called()
    packaging.assert_not_called()
    migrations.assert_not_called()


@pytest.mark.usefixtures("logged_in")
def test_database_design_safe_labels_and_framework_structure(client, owned_draft):
    raw = json.loads((_ROOT / "examples" / "leave_approvals.json").read_text(encoding="utf-8"))
    raw["entities"][0]["rules"][0]["message"] = '<script>alert("unsafe")</script>'
    owned_draft.spec = raw
    owned_draft.save()
    response = client.get(f"/drafts/{owned_draft.pk}/")
    assert response.status_code == 200
    content = response.content.decode()
    assert "<script>alert" not in content and "&lt;script&gt;" in content
    assert "core_appforgetransitionaudit" in content and "auth_user" in content
    assert "object_pk" in content and "not a database foreign key" in content
    assert "appforge_owner_id" in content and "appforge_revision" in content
    assert "role=\"region\"" in content and "Relationships (text alternative)" in content


@pytest.mark.usefixtures("logged_in")
def test_database_design_is_revalidated_before_build(client, owned_draft, monkeypatch, web_runtime):
    from generator.db_design import DesignError
    from web import spec_review
    import web.job_worker as worker
    render, package = Mock(), Mock()
    monkeypatch.setattr(worker, 'generate_project', render)
    monkeypatch.setattr(worker, 'build_package', package)
    monkeypatch.setattr(spec_review, 'describe_design', Mock(side_effect=DesignError('collision')))
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': 1})
    assert response.status_code == 202
    job = _execute_job(client, response, web_runtime)
    status = client.get(response.json()['status_url']).json()
    assert job.status == 'failed' and status['error_code'] == 'INVALID_SAVED_SPEC'
    render.assert_not_called(); package.assert_not_called()


@pytest.mark.usefixtures("logged_in")
def test_preparation_rejects_blocking_database_design_error(client, monkeypatch, web_runtime):
    from generator.db_design import DesignError
    from web import spec_review
    import web.job_worker as worker
    render, package = Mock(), Mock()
    monkeypatch.setattr(worker, 'generate_project', render)
    monkeypatch.setattr(worker, 'build_package', package)
    monkeypatch.setattr(spec_review, 'describe_design', Mock(side_effect=DesignError('Generated database table names collide.')))
    response = _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'})
    assert response.status_code == 202
    web_runtime.spec_generator.assert_not_called()
    assert _execute_job(client, response, web_runtime).status == 'failed'
    payload = client.get(response.json()['status_url']).json()
    assert payload['error_code'] == 'INVALID_DATABASE_DESIGN' and 'table names' in payload['message']
    web_runtime.spec_generator.assert_called_once()
    render.assert_not_called(); package.assert_not_called()


def test_draft_migration_preserves_owned_and_unclaimed_records(web_runtime):
    from copy import deepcopy
    from django.db.migrations.executor import MigrationExecutor
    alias = "draft_upgrade"
    config = deepcopy(connections.databases["default"])
    config["NAME"] = web_runtime.root / "draft-upgrade.sqlite3"
    connections.databases[alias] = config
    connection = connections[alias]
    try:
        executor = MigrationExecutor(connection)
        previous = [node for node in executor.loader.graph.leaf_nodes() if node[0] != "web"]
        previous.append(("web", "0002_generationrequest_owner"))
        executor.migrate(previous)
        old_apps = executor.loader.project_state(previous).apps
        user = old_apps.get_model(settings.AUTH_USER_MODEL).objects.using(alias).create(username="legacy-owner")
        old_model = old_apps.get_model("web", "GenerationRequest")
        for owner_id in (None, user.pk):
            old_model.objects.using(alias).create(owner_id=owner_id, client_ip="192.0.2.1", prompt="Legacy",
                theme="forest", status="completed", zip_path="legacy.zip", pdf_path="legacy.pdf")
        original = list(old_model.objects.using(alias).order_by("pk").values())
        executor = MigrationExecutor(connection)
        targets = executor.loader.graph.leaf_nodes()
        executor.migrate(targets)
        apps = executor.loader.project_state(targets).apps
        upgraded = list(apps.get_model("web", "GenerationRequest").objects.using(alias).order_by("pk").values())
        for row in upgraded:
            assert row.pop("draft_id") is None
            assert row.pop("draft_revision") is None
            assert row.pop("built_spec") is None
        assert upgraded == original
        assert apps.get_model("web", "SpecDraft").objects.using(alias).count() == 0
    finally:
        connection.close()
        del connections[alias]
        del connections.databases[alias]


@pytest.mark.usefixtures("logged_in")
def test_preparation_saves_owned_validated_draft_without_building(client, monkeypatch, web_runtime):
    from generator import generate
    import web.job_worker as worker
    from web.jobs import claim_next
    from web.models import GenerationRequest, BackgroundJob
    render, package, migrations = Mock(), Mock(), Mock()
    monkeypatch.setattr(worker, 'generate_project', render)
    monkeypatch.setattr(worker, 'build_package', package)
    monkeypatch.setattr(generate, '_run_makemigrations', migrations)
    before = set(web_runtime.root.rglob('*'))
    response = client.post('/generate/', {'prompt': 'Library', 'theme': 'forest', 'owner': 9999,
        'zip_path': 'client.zip', 'pdf_path': 'client.pdf'}, HTTP_IDEMPOTENCY_KEY='a' * 32)
    assert response.status_code == 202
    job = BackgroundJob.objects.get(pk=response.json()['job_id'])
    draft = job.draft
    assert draft.owner_id == int(client.session['_auth_user_id']) and draft.state == 'preparing' and draft.spec is None
    web_runtime.spec_generator.assert_not_called()
    assert worker.run_claimed(claim_next(), provider=web_runtime.spec_generator)
    draft.refresh_from_db()
    assert draft.original_prompt == 'Library' and draft.selected_theme == 'forest'
    assert draft.spec['theme'] == 'forest' and draft.state == 'ready'
    assert client.get(response.json()['status_url']).json()['next_url'] == f'/drafts/{draft.pk}/'
    assert GenerationRequest.objects.count() == 0
    web_runtime.spec_generator.assert_called_once_with(prompt='Library', theme='forest')
    render.assert_not_called(); package.assert_not_called(); migrations.assert_not_called()
    assert set(web_runtime.root.rglob('*')) == before


@pytest.mark.usefixtures("logged_in")
def test_prepare_and_design_review_do_not_generate_or_call_provider_again(client, monkeypatch, web_runtime):
    from generator import generate
    import web.job_worker as worker
    from web.jobs import claim_next
    codegen, package, migration = Mock(), Mock(), Mock()
    monkeypatch.setattr(worker, 'generate_project', codegen)
    monkeypatch.setattr(worker, 'build_package', package)
    monkeypatch.setattr(generate, '_run_makemigrations', migration)
    prepared = client.post('/generate/', {'prompt': 'Library', 'theme': 'forest'}, HTTP_IDEMPOTENCY_KEY='e' * 32)
    assert prepared.status_code == 202
    web_runtime.spec_generator.assert_not_called()
    assert worker.run_claimed(claim_next(), provider=web_runtime.spec_generator)
    review_url = client.get(prepared.json()['status_url']).json()['next_url']
    response = client.get(review_url)
    assert response.status_code == 200 and b'core_entry' in response.content
    web_runtime.spec_generator.assert_called_once_with(prompt='Library', theme='forest')
    codegen.assert_not_called(); package.assert_not_called(); migration.assert_not_called()


@pytest.mark.usefixtures("logged_in")
def test_preparation_failures_consume_ip_allowance(client, monkeypatch, web_runtime):
    from web import rate_limit
    from web.models import SpecDraft
    monkeypatch.setattr(rate_limit.settings, 'APPFORGE_IP_DAILY_LIMIT', 2)
    provider = Mock(side_effect=RuntimeError('SYNTHETIC_INTERNAL_MARKER'))
    for _ in range(2):
        response = _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'})
        assert response.status_code == 202
        assert _execute_job(client, response, web_runtime, provider=provider).status == 'failed'
        assert b'SYNTHETIC_INTERNAL_MARKER' not in client.get(response.json()['status_url']).content
    assert _enqueue_preparation(client, {'prompt': 'Library'}).status_code == 429
    assert provider.call_count == 2
    assert SpecDraft.objects.filter(state='preparation_failed', spec__isnull=True).count() == 2


@pytest.mark.usefixtures("logged_in")
def test_legacy_build_ip_limit_also_blocks_preparation(client, monkeypatch, web_runtime):
    from web import rate_limit
    from web.models import GenerationRequest
    monkeypatch.setattr(rate_limit.settings, "APPFORGE_IP_DAILY_LIMIT", 1)
    GenerationRequest.objects.create(client_ip="127.0.0.1", prompt="Legacy", theme="forest", status="completed")
    assert _enqueue_preparation(client, {"prompt": "Library"}).status_code == 429
    web_runtime.spec_generator.assert_not_called()


@pytest.mark.usefixtures("logged_in")
def test_valid_draft_edit_replaces_spec_without_original_prompt_constraints(client, owned_draft, web_runtime):
    edited = {"app_name": "EditedInventory", "theme": "ocean", "roles": ["manager", "viewer"],
        "entities": [{"name": "Product", "fields": [{"name": "sku", "type": "text", "unique": True}],
                      "permissions": {"manager": "crud", "viewer": "r"}}]}
    response = client.post(f"/drafts/{owned_draft.pk}/", {"spec_json": json.dumps(edited), "revision": 1,
        "owner": 9999, "zip_path": "evil.zip"})
    assert response.status_code == 302
    owned_draft.refresh_from_db()
    assert owned_draft.spec["app_name"] == "EditedInventory"
    assert owned_draft.spec["theme"] == "ocean"
    assert owned_draft.spec["roles"] == ["manager", "viewer"]
    assert owned_draft.spec["entities"][0]["fields"][0]["name"] == "sku"
    assert owned_draft.revision == 2 and owned_draft.state == "ready"
    assert owned_draft.original_prompt == "Library with books" and owned_draft.selected_theme == "forest"
    assert owned_draft.owner_id == int(client.session["_auth_user_id"])
    web_runtime.spec_generator.assert_not_called()


@pytest.mark.parametrize("problem", ["syntax", "name", "role", "foreignkey", "extra", "html"])
@pytest.mark.usefixtures("logged_in")
def test_invalid_draft_edits_preserve_saved_spec(client, owned_draft, problem):
    from copy import deepcopy
    original = deepcopy(owned_draft.spec)
    invalid = deepcopy(original)
    if problem == "name":
        invalid["app_name"] = "../escape"
    elif problem == "role":
        invalid["entities"][0]["permissions"] = {"undeclared": "crud"}
    elif problem == "foreignkey":
        invalid["entities"][0]["fields"] = [{"name": "author", "type": "foreignkey", "to": "Missing"}]
    elif problem == "extra":
        invalid["artifact_path"] = "SYNTHETIC_INTERNAL_MARKER"
    editor = "{" if problem == "syntax" else '</textarea><script>alert("json")</script>' if problem == "html" else json.dumps(invalid)
    response = client.post(f"/drafts/{owned_draft.pk}/", {"spec_json": editor, "revision": 1})
    assert response.status_code == 400
    owned_draft.refresh_from_db()
    assert owned_draft.spec == original and owned_draft.revision == 1 and owned_draft.state == "ready"
    content = response.content.decode()
    assert "DraftLibrary" in content and "Specification JSON editor" in content
    assert "<script>alert" not in content
    assert "role=\"alert\"" in content


@pytest.mark.parametrize("visitor,status", [("anonymous", 401), ("other", 404)])
def test_draft_edit_denies_nonowners(client, owned_draft, visitor, status):
    from django.contrib.auth import get_user_model
    if visitor == "other":
        client.force_login(get_user_model().objects.create_user(username="edit-intruder"))
    assert client.post(f"/drafts/{owned_draft.pk}/", {"spec_json": "{}", "revision": 1}).status_code == status
    owned_draft.refresh_from_db()
    assert owned_draft.revision == 1


def test_draft_edit_requires_csrf(portal_user, owned_draft):
    client = Client(enforce_csrf_checks=True)
    client.force_login(portal_user)
    assert client.post(f"/drafts/{owned_draft.pk}/", {"spec_json": "{}", "revision": 1}).status_code == 403


@pytest.mark.usefixtures("logged_in")
def test_edited_draft_changes_real_generated_output_without_providers(client, owned_draft, web_runtime, monkeypatch):
    import zipfile
    from web import views
    from web.models import GenerationRequest
    edited = {"app_name": "EditedInventory", "theme": "ocean", "roles": ["manager", "viewer"],
        "entities": [{"name": "Product", "fields": [{"name": "sku", "type": "text", "unique": True}],
                      "permissions": {"manager": "crud", "viewer": "r"}}]}
    assert client.post(f"/drafts/{owned_draft.pk}/", {"spec_json": json.dumps(edited), "revision": 1}).status_code == 302
    provider = Mock(side_effect=AssertionError("Build called a spec provider"))
    monkeypatch.setattr(views, "generate_spec", provider)
    response = client.post(f"/drafts/{owned_draft.pk}/build/", {
        "revision": 2, "spec": "malicious client spec", "owner": 9999, "zip_path": "evil.zip"})
    assert response.status_code == 202
    from web.jobs import claim_next
    from web.job_worker import run_claimed
    job = claim_next()
    assert run_claimed(job, output_root=web_runtime.root / 'worker-output')
    job.refresh_from_db()
    record = GenerationRequest.objects.get(pk=job.result_id)
    assert record.draft_id == owned_draft.pk and record.draft_revision == 2
    assert record.theme == "ocean" and record.app_name == "EditedInventory"
    assert record.owner_id == owned_draft.owner_id
    with zipfile.ZipFile(record.zip_path) as archive:
        models = archive.read("EditedInventory/core/models.py").decode()
        registry = archive.read("EditedInventory/core/registry.py").decode()
        assert "class Product(" in models and "sku =" in models
        assert "class Book(" not in models
        assert "manager" in registry and "viewer" in registry
        assert archive.read("EditedInventory/static/theme.css") == (_ROOT / "themes/ocean.css").read_bytes()
    owned_draft.refresh_from_db()
    assert owned_draft.state == "built"
    provider.assert_not_called()
    web_runtime.spec_generator.assert_not_called()


@pytest.mark.parametrize("problem", ["traversal", "unknown_role", "missing_target", "null", "extra"])
@pytest.mark.usefixtures("logged_in")
def test_tampered_saved_draft_fails_before_rendering(client, owned_draft, monkeypatch, problem, caplog, web_runtime):
    import web.job_worker as worker
    from web.models import GenerationRequest
    if problem == "traversal":
        owned_draft.spec["app_name"] = "../SYNTHETIC_INTERNAL_MARKER"
    elif problem == "unknown_role":
        owned_draft.spec["entities"][0]["permissions"] = {"missing": "crud"}
    elif problem == "missing_target":
        owned_draft.spec["entities"][0]["fields"] = [{"name": "author", "type": "foreignkey", "to": "Missing"}]
    elif problem == "null":
        owned_draft.spec = None
    else:
        owned_draft.spec["artifact_path"] = "SYNTHETIC_INTERNAL_MARKER"
    owned_draft.save()
    render, package = Mock(), Mock()
    monkeypatch.setattr(worker, "generate_project", render)
    monkeypatch.setattr(worker, "build_package", package)
    response = client.post(f"/drafts/{owned_draft.pk}/build/", {"revision": 1})
    assert response.status_code == 202
    job = _execute_job(client, response, web_runtime)
    assert job.status == 'failed' and client.get(response.json()['status_url']).json()['error_code'] == 'INVALID_SAVED_SPEC'
    assert "SYNTHETIC_INTERNAL_MARKER" not in response.content.decode() + caplog.text
    render.assert_not_called()
    package.assert_not_called()
    owned_draft.refresh_from_db()
    assert owned_draft.state == "failed"
    record = GenerationRequest.objects.get(draft=owned_draft)
    assert record.owner_id == owned_draft.owner_id and record.status == "failed"
    assert record.zip_path == "" and record.pdf_path == ""


@pytest.mark.parametrize("visitor,status", [("anonymous", 401), ("other", 404)])
def test_build_denies_nonowners(client, owned_draft, monkeypatch, web_runtime, visitor, status):
    from django.contrib.auth import get_user_model
    from web import views
    if visitor == "other":
        client.force_login(get_user_model().objects.create_user(username="build-intruder"))
    render = Mock()
    monkeypatch.setattr(views, "generate_project", render)
    assert client.post(f"/drafts/{owned_draft.pk}/build/", {"revision": 1}).status_code == status
    render.assert_not_called()
    web_runtime.spec_generator.assert_not_called()
    owned_draft.refresh_from_db()
    assert owned_draft.state == "ready"


@pytest.mark.usefixtures("logged_in")
def test_build_and_edit_reject_stale_revisions(client, owned_draft, monkeypatch):
    from web import views
    render = Mock()
    monkeypatch.setattr(views, "generate_project", render)
    assert client.post(f"/drafts/{owned_draft.pk}/", {"revision": 1, "spec_json": json.dumps(owned_draft.spec)}).status_code == 302
    assert client.post(f"/drafts/{owned_draft.pk}/", {"revision": 1, "spec_json": "{}"}).status_code == 409
    assert client.post(f"/drafts/{owned_draft.pk}/build/", {"revision": 1}).status_code == 409
    assert client.post(f"/drafts/{owned_draft.pk}/build/", {}).status_code == 409
    assert client.get(f"/drafts/{owned_draft.pk}/build/").status_code == 405
    render.assert_not_called()


@pytest.mark.usefixtures("logged_in")
def test_failed_draft_build_retry_preserves_earlier_artifacts(client, owned_draft, web_runtime, monkeypatch):
    import web.job_worker as worker
    from web.models import GenerationRequest
    build_url = f'/drafts/{owned_draft.pk}/build/'
    first = client.post(build_url, {'revision': 1})
    first_job = _execute_job(client, first, web_runtime)
    assert first_job.status == 'succeeded'
    first_record = first_job.result
    earlier = {pathlib.Path(path): pathlib.Path(path).read_bytes() for path in (first_record.zip_path, first_record.pdf_path)}
    assert client.post(build_url, {'revision': 1}).status_code == 409
    edited = owned_draft.spec
    edited['theme'] = 'ocean'
    assert client.post(f'/drafts/{owned_draft.pk}/', {'revision': 1, 'spec_json': json.dumps(edited)}).status_code == 302
    failed_dirs = []
    original = worker.build_package
    def fail_package(*args, **kwargs):
        out_dir = args[2] if len(args) > 2 else kwargs['out_dir']
        failed_dirs.append(out_dir)
        original(*args, **kwargs)
        raise OSError('SYNTHETIC_INTERNAL_MARKER')
    monkeypatch.setattr(worker, 'build_package', fail_package)
    failed = client.post(build_url, {'revision': 2})
    assert _execute_job(client, failed, web_runtime).status == 'failed'
    owned_draft.refresh_from_db()
    assert owned_draft.state == 'failed' and failed_dirs
    assert all(not path.exists() for path in failed_dirs)
    assert all(path.read_bytes() == content for path, content in earlier.items())
    monkeypatch.setattr(worker, 'build_package', original)
    retry = client.post(build_url, {'revision': 2})
    retry_job = _execute_job(client, retry, web_runtime)
    assert retry_job.status == 'succeeded'
    retry_record = retry_job.result
    assert pathlib.Path(retry_record.zip_path).parent != pathlib.Path(first_record.zip_path).parent
    import zipfile
    with zipfile.ZipFile(retry_record.zip_path) as archive:
        assert archive.read(f'{retry_record.app_name}/static/theme.css') == (_ROOT / 'themes/ocean.css').read_bytes()
    assert all(path.read_bytes() == content for path, content in earlier.items())
    assert GenerationRequest.objects.filter(draft=owned_draft).count() == 3
    assert client.post(build_url, {'revision': 2}).status_code == 409


@pytest.mark.usefixtures("logged_in")
def test_last_preparation_slot_still_allows_its_build(client, web_runtime, monkeypatch):
    from web import rate_limit
    monkeypatch.setattr(rate_limit.settings, 'APPFORGE_IP_DAILY_LIMIT', 1)
    prepared = _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'})
    job = _execute_job(client, prepared, web_runtime)
    assert job.status == 'succeeded'
    assert _enqueue_preparation(client, {'prompt': 'Library'}).status_code == 429
    build = client.post(f'/drafts/{job.draft_id}/build/', {'revision': job.revision})
    assert _execute_job(client, build, web_runtime).status == 'succeeded'


@pytest.mark.usefixtures("logged_in")
def test_failed_builds_consume_ip_allowance(client, owned_draft, monkeypatch, web_runtime):
    from web import rate_limit
    import web.job_worker as worker
    monkeypatch.setattr(rate_limit.settings, 'APPFORGE_IP_DAILY_LIMIT', 1)
    render = Mock(side_effect=OSError('SYNTHETIC_INTERNAL_MARKER'))
    monkeypatch.setattr(worker, 'generate_project', render)
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': 1})
    assert _execute_job(client, response, web_runtime).status == 'failed'
    assert client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': 1}).status_code == 429
    render.assert_called_once()


def test_expired_session_cannot_build(client, portal_user, owned_draft, web_runtime):
    client.force_login(portal_user)
    client.session.flush()
    response = client.post(f"/drafts/{owned_draft.pk}/build/", {"revision": 1})
    assert response.status_code == 401 and response.json()["error_code"] == "AUTHENTICATION_REQUIRED"
    web_runtime.spec_generator.assert_not_called()


@pytest.fixture
def committed_web_database(web_runtime):
    """Use committed temporary rows so another thread can observe build claims."""
    assert pathlib.Path(connections["default"].settings_dict["NAME"]).parent == web_runtime.root
    yield
    from django.contrib.auth import get_user_model
    from django.contrib.sessions.models import Session
    from web.models import GenerationRequest, SpecDraft, TerminalQueryAttempt
    TerminalQueryAttempt.objects.all().delete()
    GenerationRequest.objects.all().delete()
    SpecDraft.objects.all().delete()
    get_user_model().objects.all().delete()
    Session.objects.all().delete()


@pytest.mark.parametrize('stage', ['prepare', 'build'])
def test_ip_budget_admission_is_atomic_across_accounts(committed_web_database, web_runtime, monkeypatch, stage):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from django.contrib.auth import get_user_model
    from web.models import BackgroundJob, GenerationRequest, SpecDraft

    monkeypatch.setattr(settings, 'APPFORGE_IP_DAILY_LIMIT', 1)
    browsers = []
    drafts = []
    for index in range(2):
        user = get_user_model().objects.create_user(username=f'peer-{index}')
        browser = Client()
        browser.force_login(user)
        browsers.append(browser)
        if stage == 'build':
            spec = json.loads((_ROOT / 'examples/library.json').read_text(encoding='utf-8'))
            drafts.append(SpecDraft.objects.create(owner=user, original_prompt='Library', selected_theme=spec['theme'],
                                                   client_ip='192.0.2.2', state='ready', spec=spec))

    def submit(index):
        if stage == 'prepare':
            return _enqueue_preparation(browsers[index], {'prompt': 'Library', 'theme': 'forest'},
                                        REMOTE_ADDR='192.0.2.2')
        return browsers[index].post(f'/drafts/{drafts[index].pk}/build/', {'revision': 1},
                                    REMOTE_ADDR='192.0.2.2')

    barrier = Barrier(2)
    def concurrent_submit(index):
        try:
            barrier.wait(timeout=10)
            return submit(index).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(concurrent_submit, range(2)))
    assert sorted(statuses) in ([202, 429], [202, 503])
    rejected = next(index for index, status in enumerate(statuses) if status != 202)
    assert submit(rejected).json()['error_code'] == 'IP_LIMIT_REACHED'
    assert BackgroundJob.objects.count() == 1
    if stage == 'prepare':
        assert SpecDraft.objects.count() == 1
    else:
        assert GenerationRequest.objects.count() == 1
        drafts[rejected].refresh_from_db()
        assert drafts[rejected].state == 'ready'
    web_runtime.spec_generator.assert_not_called()


def test_ip_budget_uses_only_middleware_verified_forwarded_identity():
    from django.http import HttpResponse
    from django.test import RequestFactory, override_settings
    from web.proxy import TrustedProxyMiddleware
    from web.rate_limit import get_client_ip

    with override_settings(TRUSTED_PROXY_IPS=['192.0.2.1']):
        endpoint = TrustedProxyMiddleware(lambda request: HttpResponse(get_client_ip(request)))
        factory = RequestFactory()
        assert endpoint(factory.get('/', REMOTE_ADDR='192.0.2.1', HTTP_X_FORWARDED_FOR='203.0.113.1')).content == b'203.0.113.1'
        assert endpoint(factory.get('/', REMOTE_ADDR='192.0.2.2', HTTP_X_FORWARDED_FOR='203.0.113.1')).content == b'192.0.2.2'
        assert endpoint(factory.get('/', REMOTE_ADDR='192.0.2.1', HTTP_X_FORWARDED_FOR='203.0.113.1, 203.0.113.2')).content == b'192.0.2.1'


def test_concurrent_draft_build_claim_commits_before_rendering(committed_web_database, client, portal_user,
                                                              owned_draft, monkeypatch, web_runtime):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    import web.job_worker as worker
    from web.jobs import claim_next
    from web.models import GenerationRequest
    started, finish = Event(), Event()
    original = worker.generate_project
    def blocked_render(*args, **kwargs):
        assert not connections['default'].in_atomic_block
        started.set()
        assert finish.wait(20), 'Timed out waiting for duplicate build checks'
        return original(*args, **kwargs)
    monkeypatch.setattr(worker, 'generate_project', blocked_render)
    client.force_login(portal_user)
    url = f'/drafts/{owned_draft.pk}/build/'
    response = client.post(url, {'revision': 1})
    assert response.status_code == 202
    def run_worker():
        try:
            job = claim_next()
            return worker.run_claimed(job, output_root=web_runtime.root / 'worker-output')
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(run_worker)
        try:
            assert started.wait(20), 'Build did not reach rendering'
            assert client.post(url, {'revision': 1}).status_code == 409
            assert client.post(f'/drafts/{owned_draft.pk}/', {'revision': 1, 'spec_json': json.dumps(owned_draft.spec)}).status_code == 409
        finally:
            finish.set()
        assert future.result(timeout=60)
    assert GenerationRequest.objects.filter(draft=owned_draft).count() == 1
    owned_draft.refresh_from_db()
    assert owned_draft.state == 'built'


@pytest.mark.parametrize("operation", ["prepare", "edit", "build"])
@pytest.mark.usefixtures("logged_in")
def test_deep_json_is_rejected_safely(client, owned_draft, web_runtime, operation):
    payload = "[" * 2000 + "0" + "]" * 2000
    if operation == "edit":
        response = client.post(f"/drafts/{owned_draft.pk}/", {"revision": 1, "spec_json": payload})
    else:
        url = "/generate/" if operation == "prepare" else f"/drafts/{owned_draft.pk}/build/"
        response = client.post(url, payload, content_type="application/json")
    assert response.status_code == 400
    owned_draft.refresh_from_db()
    assert owned_draft.revision == 1 and owned_draft.state == "ready"
    web_runtime.spec_generator.assert_not_called()


@pytest.mark.usefixtures("logged_in")
def test_valid_spec_choice_html_is_escaped_in_review(client, owned_draft):
    edited = owned_draft.spec
    edited["entities"][0]["fields"] = [{"name": "label", "type": "choice",
        "options": ['</textarea><script>alert("option")</script>']}]
    assert client.post(f"/drafts/{owned_draft.pk}/", {"revision": 1, "spec_json": json.dumps(edited)}).status_code == 302
    content = client.get(f"/drafts/{owned_draft.pk}/").content.decode()
    assert "<script>alert" not in content
    assert "&lt;script&gt;" in content


@pytest.mark.usefixtures("logged_in")
def test_review_summarizes_validated_business_settings_and_escapes_messages(client, owned_draft, web_runtime):
    edited = owned_draft.spec
    entity = edited["entities"][0]
    entity["fields"] += [{"name": "quantity", "type": "integer"},
                         {"name": "status", "type": "choice", "required": True,
                          "options": ["draft", "submitted"]}]
    entity["rules"] = [{"kind": "range", "field": "quantity", "min": 0,
                        "message": "<script>unsafe</script>"}]
    entity["calculations"] = [{"name": "amount", "expression": {"op": "field", "field": "quantity"}}]
    entity["ownership"] = {"privileged_roles": ["admin"]}
    entity["workflow"] = {"field": "status", "initial": "draft", "transitions": [
        {"name": "submit", "from_states": ["draft"], "to_state": "submitted", "roles": ["admin"],
         "effects": [{"kind": "set", "target": "self", "field": "quantity", "value": {"source": "literal", "value": 1}}]}]}
    edited["reports"] = [{"name": "pending", "entity": entity["name"], "operation": "count",
                           "filters": [{"field": "status", "operator": "eq", "value": "submitted"}],
                           "roles": ["admin"]}]
    response = client.post(f"/drafts/{owned_draft.pk}/", {"revision": 1, "spec_json": json.dumps(edited)})
    assert response.status_code == 302
    content = client.get(f"/drafts/{owned_draft.pk}/").content.decode()
    assert "Owner-scoped records" in content
    assert "Validation rules" in content and "quantity" in content
    assert "Calculated values" in content and "amount" in content
    assert "Workflow: status" in content and "submit" in content
    assert "effects:" in content and "set quantity" in content
    assert "Reports" in content and "pending: count" in content
    assert "<script>unsafe</script>" not in content and "&lt;script&gt;unsafe&lt;/script&gt;" in content
    response = client.post(f"/drafts/{owned_draft.pk}/build/", {"revision": 2})
    assert response.status_code == 202
    job = _execute_job(client, response, web_runtime)
    assert job.status == 'succeeded'
    import zipfile
    record = job.result
    with zipfile.ZipFile(record.zip_path) as archive:
        registry = archive.read(f"{record.app_name}/core/registry.py").decode()
        reports = archive.read(f"{record.app_name}/core/report_specs.py").decode()
    assert "privileged_roles" in registry and "submit" in registry and "quantity" in registry and "amount" in registry
    assert "pending" in reports and "submitted" in reports
    web_runtime.spec_generator.assert_not_called()


@pytest.mark.usefixtures("logged_in")
def test_quota_prepare_build_retry_and_failure_release(client, portal_user, monkeypatch, web_runtime, tmp_path):
    import web.job_worker as worker
    from web.jobs import claim_next
    from web.models import BackgroundJob, QuotaReservation
    prepared = client.post('/generate/', {'prompt': 'Library', 'theme': 'forest'}, HTTP_IDEMPOTENCY_KEY='d' * 32)
    assert prepared.status_code == 202
    job = BackgroundJob.objects.get(pk=prepared.json()['job_id'])
    reservation = QuotaReservation.objects.get(draft=job.draft)
    assert reservation.owner_id == portal_user.pk
    assert worker.run_claimed(claim_next(), provider=web_runtime.spec_generator, output_root=tmp_path)
    draft = job.draft
    draft.refresh_from_db()
    url = f'/drafts/{draft.pk}/build/'
    original = worker.generate_project
    monkeypatch.setattr(worker, 'generate_project', Mock(side_effect=OSError('synthetic')))
    assert client.post(url, {'revision': draft.revision}).status_code == 202
    assert not worker.run_claimed(claim_next(), output_root=tmp_path)
    assert QuotaReservation.objects.filter(pk=reservation.pk).exists()
    monkeypatch.setattr(worker, 'generate_project', original)
    assert client.post(url, {'revision': draft.revision}).status_code == 202
    assert worker.run_claimed(claim_next(), output_root=tmp_path)
    assert client.post(url, {'revision': draft.revision}).status_code == 409
    assert list(QuotaReservation.objects.filter(owner=portal_user).values_list('pk', flat=True)) == [reservation.pk]


@pytest.mark.usefixtures("logged_in")
def test_quota_failed_preparation_releases_once(client, portal_user, monkeypatch):
    from web.jobs import claim_next
    from web.job_worker import run_claimed
    from web.models import BackgroundJob, QuotaReservation
    from web.quota import fail_preparation
    response = client.post('/generate/', {'prompt': 'Library', 'theme': 'forest'}, HTTP_IDEMPOTENCY_KEY='f' * 32)
    assert response.status_code == 202
    def fail(**kwargs):
        raise RuntimeError('synthetic')
    assert not run_claimed(claim_next(), provider=fail)
    job = BackgroundJob.objects.get(pk=response.json()['job_id'])
    draft = job.draft
    assert client.get(response.json()['status_url']).json()['status'] == 'failed'
    assert not QuotaReservation.objects.filter(draft=draft).exists()
    fail_preparation(draft)
    assert not QuotaReservation.objects.filter(draft=draft).exists()


def test_quota_simultaneous_final_slot(committed_web_database, client, portal_user, monkeypatch, web_runtime):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from web import views
    from web.models import QuotaReservation, BackgroundJob
    barrier = Barrier(2)
    monkeypatch.setattr(views.settings, 'APPFORGE_DAILY_GENERATION_LIMIT', 1)
    monkeypatch.setattr(views.settings, 'APPFORGE_IP_DAILY_LIMIT', 50)
    client.force_login(portal_user)
    cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
    def request(key):
        browser = Client()
        browser.cookies[settings.SESSION_COOKIE_NAME] = cookie
        try:
            barrier.wait(timeout=20)
            return browser.post('/generate/', {'prompt': 'Library', 'theme': 'forest'}, HTTP_IDEMPOTENCY_KEY=key * 32).status_code
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = list(executor.map(request, ['1', '2']))
    assert statuses.count(202) == 1 and all(status in (202, 429, 503) for status in statuses)
    assert QuotaReservation.objects.filter(owner=portal_user).count() == 1
    assert BackgroundJob.objects.filter(owner=portal_user).count() == 1
    web_runtime.spec_generator.assert_not_called()
    if 503 in statuses:
        remaining_key = '1' if statuses[0] == 503 else '2'
        assert _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'}, HTTP_IDEMPOTENCY_KEY=remaining_key * 32).status_code == 429


def test_concurrent_admission_does_not_leak_quota(committed_web_database, client, portal_user, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from web.models import BackgroundJob, QuotaReservation, SpecDraft
    from web.jobs import claim_next

    monkeypatch.setattr(settings, 'APPFORGE_MAX_ACCOUNT_JOBS', 1)
    monkeypatch.setattr(settings, 'APPFORGE_MAX_QUEUED_JOBS', 1)
    monkeypatch.setattr(settings, 'APPFORGE_MAX_RUNNING_JOBS', 0)
    monkeypatch.setattr(settings, 'APPFORGE_IP_DAILY_LIMIT', 50)
    client.force_login(portal_user)
    cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
    barrier = Barrier(2)
    def request(key):
        browser = Client()
        browser.cookies[settings.SESSION_COOKIE_NAME] = cookie
        try:
            barrier.wait(timeout=20)
            return browser.post('/generate/', {'prompt': 'Library', 'theme': 'forest'}, HTTP_IDEMPOTENCY_KEY=key * 32).status_code
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(request, ['a', 'b']))
    assert sorted(statuses) == [202, 503]
    assert BackgroundJob.objects.filter(owner=portal_user, status='queued').count() == 1
    assert QuotaReservation.objects.filter(owner=portal_user).count() == 1
    assert SpecDraft.objects.filter(owner=portal_user).count() == 1
    assert claim_next() is None
    monkeypatch.setattr(settings, 'APPFORGE_MAX_RUNNING_JOBS', 1)
    assert claim_next() is not None
    assert claim_next() is None


def test_bounded_offline_load_exercise(committed_web_database, web_runtime, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from time import perf_counter
    from statistics import median
    import tracemalloc
    from django.contrib.auth import get_user_model
    from web.jobs import claim_next
    from web.job_worker import run_claimed
    from web.models import BackgroundJob, QuotaReservation, SpecDraft

    monkeypatch.setattr(settings, 'APPFORGE_IP_DAILY_LIMIT', 50)
    clients = []
    for index in range(4):
        user = get_user_model().objects.create_user(username=f'load-{index}')
        browser = Client(REMOTE_ADDR=f'192.0.2.{index + 1}')
        browser.force_login(user)
        clients.append((user, browser))
    barrier = Barrier(len(clients))
    def enqueue(item):
        index, (_, browser) = item
        try:
            barrier.wait(timeout=20)
            response = browser.post('/generate/', {'prompt': 'Library', 'theme': 'forest'},
                                    HTTP_IDEMPOTENCY_KEY=f'{index + 1:032x}')
            return response.status_code, response.json()
        finally:
            connections.close_all()
    tracemalloc.start()
    started = perf_counter()
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(enqueue, enumerate(clients)))
    assert all(status in (202, 503) for status, _ in responses)
    accepted = [(index, data) for index, (status, data) in enumerate(responses) if status == 202]
    assert accepted
    for index, data in accepted:
        assert clients[(index + 1) % 4][1].get(data['status_url']).status_code == 404
    completed = 0
    while job := claim_next():
        assert run_claimed(job, provider=web_runtime.spec_generator, output_root=web_runtime.root / 'generated_output')
        completed += 1
    build_ids = []
    for index, data in accepted:
        preparation = BackgroundJob.objects.get(pk=data['job_id'])
        response = clients[index][1].post(f'/drafts/{preparation.draft_id}/build/', {'revision': preparation.revision})
        assert response.status_code == 202
        build_ids.append(response.json()['job_id'])
    while job := claim_next():
        assert run_claimed(job, provider=web_runtime.spec_generator, output_root=web_runtime.root / 'generated_output')
    elapsed = perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    jobs = list(BackgroundJob.objects.filter(pk__in=[data['job_id'] for _, data in accepted]))
    waits = [(job.started_at - job.created_at).total_seconds() for job in jobs]
    assert completed == len(accepted) == len(jobs)
    assert all(job.status == 'succeeded' for job in jobs)
    assert SpecDraft.objects.filter(state='built').count() == completed
    assert QuotaReservation.objects.count() == completed
    builds = list(BackgroundJob.objects.select_related('result').filter(pk__in=build_ids))
    assert len(builds) == completed
    for build in builds:
        assert build.status == 'succeeded' and build.result.status == 'completed'
        assert pathlib.Path(build.result.zip_path).is_file() and pathlib.Path(build.result.pdf_path).is_file()
        assert all(stage in build.measurement.values for stage in
                   ('render_seconds', 'migration_seconds', 'packaging_seconds', 'job_seconds'))
    for index, data in accepted:
        build = next(item for item in builds if item.draft_id == BackgroundJob.objects.get(pk=data['job_id']).draft_id)
        assert clients[(index + 1) % 4][1].get(f'/download/{build.result_id}/zip/').status_code == 404
    # Force one short SQLite write collision in this temporary database.
    import sqlite3
    lock = sqlite3.connect(str(settings.DATABASES['default']['NAME']), timeout=1)
    try:
        lock.execute('BEGIN IMMEDIATE')
        with connections['default'].cursor() as cursor:
            cursor.execute('PRAGMA busy_timeout=50')
        busy_response = clients[0][1].post('/generate/', {'prompt': 'Library', 'theme': 'forest'},
                                           HTTP_IDEMPOTENCY_KEY='f' * 32)
        assert busy_response.status_code == 503
    finally:
        lock.rollback()
        lock.close()
        with connections['default'].cursor() as cursor:
            cursor.execute('PRAGMA busy_timeout=5000')
    assert QuotaReservation.objects.count() == completed
    print('OFFLINE_LOAD', json.dumps({'requests': len(clients), 'accepted': completed,
          'busy': sum(status == 503 for status, _ in responses), 'elapsed_seconds': round(elapsed, 3),
          'jobs_per_second': round((completed + len(builds)) / elapsed, 3), 'median_queue_seconds': round(median(waits), 4),
          'max_queue_seconds': round(max(waits), 4), 'python_peak_bytes': peak, 'workers': 1,
          'forced_lock_busy': busy_response.status_code}))


def test_quota_accounts_share_ip_but_not_account_allowance(client, portal_user, monkeypatch, web_runtime):
    from django.contrib.auth import get_user_model
    from web import views
    from web.models import QuotaReservation
    monkeypatch.setattr(views.settings, 'APPFORGE_DAILY_GENERATION_LIMIT', 1)
    monkeypatch.setattr(views.settings, 'APPFORGE_IP_DAILY_LIMIT', 2)
    other = get_user_model().objects.create_user(username='quota-other')
    for user in (portal_user, other):
        client.force_login(user)
        response = _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'})
        assert response.status_code == 202
        assert _execute_job(client, response, web_runtime).status == 'succeeded'
    assert QuotaReservation.objects.filter(owner=portal_user).count() == 1
    assert QuotaReservation.objects.filter(owner=other).count() == 1
    assert _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'}).json()['error_code'] == 'IP_LIMIT_REACHED'


@pytest.mark.usefixtures("logged_in")
def test_quota_later_day_build_and_legacy_first_build(client, portal_user, owned_draft, monkeypatch, web_runtime):
    from datetime import date
    from web import quota, views
    from web.models import QuotaReservation
    monkeypatch.setattr(views.settings, 'APPFORGE_DAILY_GENERATION_LIMIT', 2)
    monkeypatch.setattr(views.settings, 'APPFORGE_IP_DAILY_LIMIT', 50)
    today = date(2026, 10, 31)
    monkeypatch.setattr(quota, 'quota_today', lambda: today)
    prepared = _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'})
    job = _execute_job(client, prepared, web_runtime)
    assert QuotaReservation.objects.get(draft_id=job.draft_id).quota_date == today
    tomorrow = date(2026, 11, 1)
    monkeypatch.setattr(quota, 'quota_today', lambda: tomorrow)
    build = client.post(f'/drafts/{job.draft_id}/build/', {'revision': job.revision})
    assert _execute_job(client, build, web_runtime).status == 'succeeded'
    assert QuotaReservation.objects.get(draft_id=job.draft_id).quota_date == today
    legacy = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': 1})
    assert _execute_job(client, legacy, web_runtime).status == 'succeeded'
    assert QuotaReservation.objects.get(draft=owned_draft).quota_date == tomorrow
    assert QuotaReservation.objects.filter(owner=portal_user, quota_date=tomorrow).count() == 1


@pytest.mark.usefixtures("logged_in")
def test_quota_review_history_download_and_other_user_access(client, portal_user, owned_draft, monkeypatch, web_runtime):
    from django.contrib.auth import get_user_model
    from web import views
    from web.models import QuotaReservation
    monkeypatch.setattr(views.settings, 'APPFORGE_IP_DAILY_LIMIT', 50)
    assert client.get(f'/drafts/{owned_draft.pk}/').status_code == 200
    assert client.get('/history/').status_code == 200
    assert client.post(f'/drafts/{owned_draft.pk}/', {'revision': 1, 'spec_json': '{}'}).status_code == 400
    assert QuotaReservation.objects.count() == 0
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': 1})
    job = _execute_job(client, response, web_runtime)
    assert job.status == 'succeeded'
    for kind in ('zip', 'pdf'):
        response = client.get(f'/download/{job.result_id}/{kind}/')
        assert response.status_code == 200
        b''.join(response.streaming_content)
    assert client.get('/history/').status_code == 200
    assert QuotaReservation.objects.count() == 1
    other = get_user_model().objects.create_user(username='quota-intruder')
    client.force_login(other)
    assert client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': 1}).status_code == 404
    assert client.get(f'/download/{job.result_id}/zip/').status_code == 404
    assert QuotaReservation.objects.count() == 1


def test_quota_date_uses_configured_timezone(monkeypatch):
    from datetime import datetime, timezone as dt_timezone, date
    from zoneinfo import ZoneInfo
    from django.utils import timezone
    from web.quota import quota_today
    with timezone.override(ZoneInfo("UTC")):
        monkeypatch.setattr(settings, "TIME_ZONE", "Asia/Kolkata")
        timezone.get_default_timezone.cache_clear()
        monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 31, 20, 0, tzinfo=dt_timezone.utc))
        try:
            assert quota_today() == date(2026, 11, 1)
        finally:
            timezone.get_default_timezone.cache_clear()


@pytest.mark.usefixtures("logged_in")
def test_quota_exhaustion_and_untrusted_values(client, portal_user, monkeypatch, web_runtime):
    from web import views
    from web.models import BackgroundJob, QuotaReservation
    monkeypatch.setattr(views.settings, 'APPFORGE_DAILY_GENERATION_LIMIT', 1)
    monkeypatch.setattr(views.settings, 'APPFORGE_IP_DAILY_LIMIT', 50)
    result = _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest', 'owner': '999', 'quota_date': '1900-01-01', 'slot': '999'})
    assert result.status_code == 202
    job = BackgroundJob.objects.get(pk=result.json()['job_id'])
    reservation = QuotaReservation.objects.get(draft=job.draft)
    assert reservation.owner_id == portal_user.pk and reservation.slot == 1
    assert str(reservation.quota_date) != '1900-01-01'
    assert _execute_job(client, result, web_runtime).status == 'succeeded'
    response = _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'})
    assert response.status_code == 429 and response.json()['error_code'] == 'ACCOUNT_LIMIT_REACHED'
    web_runtime.spec_generator.assert_called_once()
    assert b'Account allowance: 0/1 today' in client.get('/workbench/').content


def test_quota_locked_database_retries_are_bounded(owned_draft, monkeypatch):
    from django.db import OperationalError
    from web import quota
    failure = Mock(side_effect=OperationalError("database is locked"))
    sleeps = Mock()
    monkeypatch.setattr(quota.QuotaReservation.objects, "filter", failure)
    monkeypatch.setattr(quota.time, "sleep", sleeps)
    with pytest.raises(quota.QuotaBusy):
        quota.reserve(owned_draft)
    assert failure.call_count == 5 and sleeps.call_count == 4


def test_quota_release_retries_locks_and_is_idempotent(owned_draft, monkeypatch):
    from django.db import OperationalError
    from web import quota
    from web.models import QuotaReservation
    owned_draft.state = "preparing"
    owned_draft.save()
    reservation = QuotaReservation.objects.create(owner=owned_draft.owner, draft=owned_draft,
        quota_date=quota.quota_today(), slot=1)
    original = quota.SpecDraft.objects.filter
    calls = []
    def locked_then_available(*args, **kwargs):
        calls.append(1)
        if len(calls) <= 2:
            raise OperationalError("database is locked")
        return original(*args, **kwargs)
    monkeypatch.setattr(quota.SpecDraft.objects, "filter", locked_then_available)
    monkeypatch.setattr(quota.time, "sleep", Mock())
    quota.fail_preparation(owned_draft)
    quota.fail_preparation(owned_draft)
    assert len(calls) == 4
    assert not QuotaReservation.objects.filter(pk=reservation.pk).exists()
    owned_draft.refresh_from_db()
    assert owned_draft.state == "preparation_failed"


def test_quota_migration_preserves_existing_drafts_and_generations(web_runtime):
    from copy import deepcopy
    from django.db.migrations.executor import MigrationExecutor
    alias = "quota_upgrade"
    config = deepcopy(connections.databases["default"])
    config["NAME"] = web_runtime.root / "quota-upgrade.sqlite3"
    connections.databases[alias] = config
    connection = connections[alias]
    try:
        executor = MigrationExecutor(connection)
        previous = [node for node in executor.loader.graph.leaf_nodes() if node[0] != "web"]
        previous.append(("web", "0003_specdraft_generationrequest_draft"))
        executor.migrate(previous)
        apps = executor.loader.project_state(previous).apps
        user = apps.get_model(settings.AUTH_USER_MODEL).objects.using(alias).create(username="old-owner")
        draft = apps.get_model("web", "SpecDraft").objects.using(alias).create(owner_id=user.pk,
            original_prompt="Legacy", selected_theme="forest", client_ip="127.0.0.1", state="ready", spec={"app_name": "Legacy"})
        old_records = apps.get_model("web", "GenerationRequest")
        old_records.objects.using(alias).create(owner_id=user.pk, draft_id=draft.pk, client_ip="127.0.0.1", prompt="Legacy", theme="forest", status="completed")
        old_records.objects.using(alias).create(owner_id=None, client_ip="127.0.0.1", prompt="Unclaimed", theme="forest", status="failed")
        old_drafts = list(apps.get_model("web", "SpecDraft").objects.using(alias).values())
        original = list(old_records.objects.using(alias).order_by("pk").values())
        executor = MigrationExecutor(connection)
        targets = executor.loader.graph.leaf_nodes()
        executor.migrate(targets)
        apps = executor.loader.project_state(targets).apps
        upgraded_drafts = list(apps.get_model("web", "SpecDraft").objects.using(alias).values())
        for draft in upgraded_drafts:
            assert draft.pop('access_requirements') is None
            assert draft.pop('requirement_decisions') == {}
            assert draft.pop('prompt_locale') == 'en'
            assert draft.pop('interpreted_prompt') == ''
            assert draft.pop('interpretation_confirmed') is False
        assert upgraded_drafts == old_drafts
        upgraded_builds = list(apps.get_model("web", "GenerationRequest").objects.using(alias).order_by("pk").values())
        for build in upgraded_builds:
            assert build.pop("built_spec") is None
        assert upgraded_builds == original
        assert apps.get_model("web", "QuotaReservation").objects.using(alias).count() == 0
    finally:
        connection.close()
        del connections[alias]
        del connections.databases[alias]


@pytest.mark.parametrize("url", ["/history/", "/builds/999/"])
def test_history_anonymous_requires_login(client, url):
    response = client.get(url)
    assert response.status_code == 302
    assert response.url == "/accounts/login/?next=" + url
    assert b'href="/history/"' not in client.get("/").content


@pytest.mark.usefixtures("logged_in")
def test_history_empty_state_and_navigation(client):
    response = client.get("/history/")
    assert response.status_code == 200
    assert response["Cache-Control"] == "private, no-store"
    assert b"No specifications yet" in response.content and b"No builds yet" in response.content
    assert b'href="/history/"' in response.content
    assert client.post("/history/").status_code == 405


@pytest.mark.usefixtures("logged_in")
def test_history_owned_legacy_and_account_isolation(client, portal_user, owned_draft):
    from django.contrib.auth import get_user_model
    from web.models import GenerationRequest, SpecDraft
    other = get_user_model().objects.create_user(username="history-other")
    foreign_draft = SpecDraft.objects.create(owner=other, original_prompt="Private", selected_theme="forest",
        spec={"app_name": "SecretOtherDraft"}, client_ip="127.0.0.1", state="ready")
    records = []
    for owner, name in ((portal_user, "OwnedLegacy"), (other, "SecretOtherBuild"), (None, "SecretUnclaimed")):
        records.append(GenerationRequest.objects.create(owner=owner, client_ip="127.0.0.1", prompt="Library",
            theme="ocean", app_name=name, status="completed"))
    content = client.get("/history/").content.decode()
    assert "OwnedLegacy" in content and "Legacy generation" in content and "DraftLibrary" in content
    assert f'/drafts/{owned_draft.pk}/' in content
    assert f'/drafts/{foreign_draft.pk}/' not in content
    for record in records[1:]:
        assert record.app_name not in content
        assert f'/builds/{record.pk}/' not in content and f'/download/{record.pk}/' not in content
        assert client.get(f'/builds/{record.pk}/').status_code == 404
        assert client.get(f'/download/{record.pk}/zip/').status_code == 404
        assert client.get(f'/download/{record.pk}/pdf/').status_code == 404
    assert client.get(f'/builds/{records[0].pk}/').status_code == 200


@pytest.mark.usefixtures("logged_in")
def test_history_statuses_and_success_only_downloads(client, portal_user):
    from web.models import SpecDraft, GenerationRequest
    for state, label in SpecDraft.State.choices:
        draft = SpecDraft.objects.create(owner=portal_user, original_prompt="Library", selected_theme="forest",
            spec={"app_name": "State" + state, "theme": "ocean"}, client_ip="127.0.0.1", state=state)
        content = client.get("/history/").content.decode()
        assert label in content
        assert (f'/drafts/{draft.pk}/' in content) == (state in {"ready", "failed", "built"})
    for status, label in (("completed", "Completed"), ("failed", "Build failed"), ("pending", "Build in progress")):
        record = GenerationRequest.objects.create(owner=portal_user, client_ip="127.0.0.1", prompt="Library",
            theme="forest", app_name="Attempt" + status, status=status, error_message="PRIVATE_INTERNAL_ERROR")
        for url in ("/history/", f'/builds/{record.pk}/'):
            content = client.get(url).content.decode()
            assert label in content and "PRIVATE_INTERNAL_ERROR" not in content
            for kind in ("zip", "pdf"):
                assert (f'/download/{record.pk}/{kind}/' in content) == (status == "completed")
        assert client.post(f'/builds/{record.pk}/').status_code == 405


@pytest.mark.usefixtures("logged_in")
def test_history_pagination_stable_equal_timestamps(client, portal_user):
    from django.utils import timezone
    from web.models import SpecDraft, GenerationRequest
    drafts, builds = [], []
    for i in range(23):
        drafts.append(SpecDraft.objects.create(owner=portal_user, original_prompt="Library", selected_theme="forest",
            spec={"app_name": f"DraftOrder{i:02d}"}, client_ip="127.0.0.1", state="ready"))
        builds.append(GenerationRequest.objects.create(owner=portal_user, client_ip="127.0.0.1", prompt="Library",
            theme="forest", app_name=f"BuildOrder{i:02d}", status="completed"))
    stamp = timezone.now()
    SpecDraft.objects.all().update(created_at=stamp)
    GenerationRequest.objects.all().update(created_at=stamp)
    for page, indexes in ((1, range(22, 12, -1)), (2, range(12, 2, -1)), (3, range(2, -1, -1))):
        response = client.get(f'/history/?drafts_page={page}&builds_page={page}')
        content = response.content.decode()
        for prefix in ("DraftOrder", "BuildOrder"):
            import re
            script = re.search(r'<script id="portal-screen-data" type="application/json">(.*?)</script>', content, re.S)
            assert script is not None
            payload = json.loads(script.group(1))
            assert payload['draft_pagination']['total'] == payload['build_pagination']['total'] == 23
            key = 'drafts' if prefix == 'DraftOrder' else 'builds'
            assert [item['name'] for item in payload[key]] == [f"{prefix}{i:02d}" for i in indexes]
            fallback = content.replace(script.group(0), '')
            actual = re.findall(prefix + r"(\d{2})", fallback)
            assert actual == [f"{i:02d}" for i in indexes]
        assert f"Page {page} of 3" in content
    content = client.get('/history/?drafts_page=2&builds_page=3').content.decode()
    assert 'drafts_page=1&amp;builds_page=3' in content
    assert 'builds_page=2&amp;drafts_page=2' in content
    assert client.get('/history/?drafts_page=invalid&builds_page=999').status_code == 200


@pytest.mark.usefixtures("logged_in")
def test_history_escaped_read_only_and_no_work(client, portal_user, owned_draft, monkeypatch, web_runtime):
    from web import views
    from web.models import SpecDraft, GenerationRequest
    owned_draft.spec["app_name"] = '<script>alert("draft")</script>'
    owned_draft.save()
    record = GenerationRequest.objects.create(owner=portal_user, draft=owned_draft, client_ip="127.0.0.1",
        prompt="Library", theme='<script>alert("theme")</script>', app_name='<script>alert("build")</script>', status="failed")
    before_drafts = list(SpecDraft.objects.values())
    before_builds = list(GenerationRequest.objects.values())
    render, package = Mock(side_effect=AssertionError("History invoked codegen")), Mock(side_effect=AssertionError("History invoked packaging"))
    monkeypatch.setattr(views, "generate_project", render)
    monkeypatch.setattr(views, "build_package", package)
    for url in ("/history/", f'/builds/{record.pk}/'):
        response = client.get(url)
        assert response.status_code == 200
        assert b"<script>alert" not in response.content and b"&lt;script&gt;" in response.content
    assert list(SpecDraft.objects.values()) == before_drafts
    assert list(GenerationRequest.objects.values()) == before_builds
    web_runtime.spec_generator.assert_not_called()
    render.assert_not_called()
    package.assert_not_called()


@pytest.fixture
def terminal_demo(web_runtime, monkeypatch):
    from web import terminal_sql
    monkeypatch.setattr(settings, "TERMINAL_SQL_DATABASE", web_runtime.root / "terminal-demo.sqlite3", raising=False)
    terminal_sql.initialize()
    return terminal_sql


@pytest.fixture
def terminal_user(portal_user):
    from django.contrib.auth.models import Permission
    portal_user.user_permissions.add(Permission.objects.get(content_type__app_label="web", codename="can_query_terminal"),
                                     Permission.objects.get(content_type__app_label="web", codename="can_modify_terminal"))
    return portal_user


def terminal_post(client, action, **data):
    return client.post("/sql/query/", json.dumps({"action": action, **data}), content_type="application/json")


def test_terminal_query_budgets_reject_before_translation(client, terminal_user, terminal_demo, monkeypatch):
    from datetime import timedelta
    from django.utils import timezone
    from web import terminal_views
    from web.models import TerminalQueryAttempt

    client.force_login(terminal_user)
    translate = Mock(return_value="DELETE FROM core_location")
    monkeypatch.setattr(terminal_views.terminal_sql, "translate", translate)
    monkeypatch.setattr(settings, "APPFORGE_TERMINAL_USER_HOURLY_LIMIT", 1)
    monkeypatch.setattr(settings, "APPFORGE_TERMINAL_DAILY_LIMIT", 1)
    first = terminal_post(client, "query", query="test")
    assert first.status_code == 200
    assert terminal_post(client, "query", query="test").status_code == 429
    assert terminal_post(client, "confirm", token=first.json()["token"]).status_code == 200
    translate.assert_called_once()
    attempt = TerminalQueryAttempt.objects.get()
    assert attempt.lease_until is None
    TerminalQueryAttempt.objects.filter(pk=attempt.pk).update(created_at=timezone.now() - timedelta(hours=2))
    assert terminal_post(client, "query", query="test").status_code == 429
    translate.assert_called_once()


def test_terminal_query_releases_slot_on_translation_error(client, terminal_user, terminal_demo, monkeypatch):
    from web import terminal_views
    from web.models import TerminalQueryAttempt

    client.force_login(terminal_user)
    translate = Mock(side_effect=[ValueError("synthetic"), "SELECT count(*) FROM core_location"])
    monkeypatch.setattr(terminal_views.terminal_sql, "translate", translate)
    assert terminal_post(client, "query", query="test").status_code == 400
    assert terminal_post(client, "query", query="test").status_code == 200
    assert TerminalQueryAttempt.objects.count() == 2
    assert not TerminalQueryAttempt.objects.exclude(lease_until=None).exists()


def test_terminal_concurrency_blocks_before_the_provider_call(committed_web_database, client, terminal_user,
                                                              terminal_demo, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from web import terminal_views
    from web.models import TerminalQueryAttempt

    monkeypatch.setattr(settings, 'APPFORGE_TERMINAL_MAX_ACTIVE', 1)
    client.force_login(terminal_user)
    other_user = get_user_model().objects.create_user(username='terminal-second')
    other_user.user_permissions.add(Permission.objects.get(content_type__app_label='web', codename='can_query_terminal'))
    other = Client()
    other.force_login(other_user)
    started, finish = Event(), Event()

    def fake_translate(prompt):
        started.set()
        assert finish.wait(10)
        return 'SELECT count(*) FROM core_location'

    translate = Mock(side_effect=fake_translate)
    monkeypatch.setattr(terminal_views.terminal_sql, 'translate', translate)

    def first_request():
        try:
            return terminal_post(client, 'query', query='first').status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(first_request)
        try:
            assert started.wait(10)
            assert terminal_post(other, 'query', query='second').status_code == 429
            translate.assert_called_once_with('first')
        finally:
            finish.set()
        assert first.result(timeout=15) == 200
    assert terminal_post(other, 'query', query='second').status_code == 200
    assert TerminalQueryAttempt.objects.count() == 2


def test_terminal_auth_methods_csrf(client, terminal_user):
    assert client.get("/sql/").status_code == 302
    assert terminal_post(client, "query", query="test").status_code == 401
    client.force_login(terminal_user)
    assert client.get("/sql/").status_code == 200
    assert client.get("/sql/query/").status_code == 405
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(terminal_user)
    assert terminal_post(strict, "query", query="test").status_code == 403


def test_terminal_confirmation_crud_and_replay(client, terminal_user, terminal_demo, monkeypatch):
    from web import terminal_views
    client.force_login(terminal_user)
    monkeypatch.setattr(terminal_views.terminal_sql, "translate", lambda question: question)
    staged = terminal_post(client, "query", query="INSERT INTO core_location(name, building_number) VALUES ('<script>x</script>', 7)")
    assert staged.status_code == 200 and staged.json()["confirmation_required"]
    assert terminal_demo.execute("SELECT count(*) FROM core_location")[1]["rows"] == [(0,)]
    token = staged.json()["token"]
    assert terminal_post(client, "confirm", token=token).status_code == 200
    assert terminal_post(client, "confirm", token=token).status_code == 400
    result = terminal_post(client, "query", query="SELECT name FROM core_location")
    assert result.json()["result"]["rows"] == [["<script>x</script>"]]
    for sql in ("UPDATE core_location SET building_number=8", "DELETE FROM core_location"):
        staged = terminal_post(client, "query", query=sql).json()
        assert terminal_post(client, "confirm", token=staged["token"]).status_code == 200
    assert "innerHTML" not in (_ROOT / "web/static/web/js/terminal.js").read_text(encoding="utf-8")


def test_terminal_permissions_cancel_expiry_and_isolation(client, terminal_user, terminal_demo, monkeypatch):
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from django.utils import timezone
    from datetime import timedelta
    from web import terminal_views
    from web.models import TerminalPending
    monkeypatch.setattr(terminal_views.terminal_sql, "translate", lambda question: question)
    client.force_login(terminal_user)
    sql = "INSERT INTO core_location(name, building_number) VALUES ('a', 1)"
    token = terminal_post(client, "query", query=sql).json()["token"]
    other = Client()
    other.force_login(get_user_model().objects.create_user(username="terminal-other"))
    assert terminal_post(other, "confirm", token=token).status_code == 403
    same_user_other_session = Client()
    same_user_other_session.force_login(terminal_user)
    assert terminal_post(same_user_other_session, "confirm", token=token).status_code == 400
    assert terminal_post(client, "cancel").status_code == 200
    assert terminal_post(client, "confirm", token=token).status_code == 400
    token = terminal_post(client, "query", query=sql).json()["token"]
    TerminalPending.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert terminal_post(client, "confirm", token=token).status_code == 400
    token = terminal_post(client, "query", query=sql).json()["token"]
    terminal_user.user_permissions.remove(Permission.objects.get(content_type__app_label="web", codename="can_modify_terminal"))
    assert terminal_post(client, "confirm", token=token).status_code == 403
    assert not TerminalPending.objects.exists()
    assert terminal_demo.execute("SELECT count(*) FROM core_location")[1]["rows"] == [(0,)]
    terminal_user.user_permissions.clear()
    assert terminal_post(client, "query", query="SELECT * FROM core_location").status_code == 403


@pytest.mark.parametrize("sql", ["SELECT * FROM auth_user", "SELECT * FROM sqlite_master", "SELECT load_extension('x')", "SELECT 1; DELETE FROM core_location", "PRAGMA database_list", "ATTACH DATABASE ':memory:' AS evil", "CREATE TABLE x(id INT)", "SELECT * FROM main.sqlite_master", "SELECT randomblob(500000000)"])
def test_terminal_blocks_unsafe_sql(client, terminal_user, terminal_demo, monkeypatch, sql):
    from web import terminal_views
    client.force_login(terminal_user)
    monkeypatch.setattr(terminal_views.terminal_sql, "translate", lambda question: sql)
    response = terminal_post(client, "query", query="test")
    assert response.status_code == 400
    assert "sqlite" not in response.json()["error"].lower()


def test_terminal_execution_limits_and_portal_isolation(client, terminal_user, terminal_demo, monkeypatch):
    import sqlite3
    from web import terminal_views
    monkeypatch.setattr(terminal_views.terminal_sql, "translate", lambda question: question)
    client.force_login(terminal_user)
    with sqlite3.connect(settings.TERMINAL_SQL_DATABASE) as db:
        db.executemany("INSERT INTO core_location(name, building_number) VALUES (?, ?)", [(str(i), i) for i in range(120)])
    from django.contrib.auth import get_user_model
    before = list(get_user_model().objects.values("pk", "username"))
    response = terminal_post(client, "query", query="SELECT * FROM core_location")
    assert len(response.json()["result"]["rows"]) == 100 and response.json()["result"]["truncated"] is True
    costly = "SELECT count(*) FROM core_location a, core_location b, core_location c, core_location d, core_location e"
    assert terminal_post(client, "query", query=costly).status_code == 400
    assert list(get_user_model().objects.values("pk", "username")) == before
    monkeypatch.setattr(settings, "TERMINAL_SQL_DATABASE", settings.DATABASES["default"]["NAME"])
    assert terminal_post(client, "query", query="SELECT * FROM auth_user").status_code == 400


def test_terminal_logout_clears_pending(client, terminal_user, terminal_demo, monkeypatch):
    from web import terminal_views
    from web.models import TerminalPending
    monkeypatch.setattr(terminal_views.terminal_sql, "translate", lambda question: "DELETE FROM core_location")
    client.force_login(terminal_user)
    assert terminal_post(client, "query", query="delete").json()["confirmation_required"]
    assert TerminalPending.objects.count() == 1
    assert client.post("/accounts/logout/").status_code == 302
    assert not TerminalPending.objects.exists()


def test_terminal_setup_is_repeatable_and_confirmation_revalidates(client, terminal_user, terminal_demo, monkeypatch):
    from django.contrib.auth import get_user_model
    from web import terminal_views
    from web.models import TerminalPending
    call_command("init_terminal_demo", verbosity=0)
    call_command("init_terminal_demo", verbosity=0)
    client.force_login(terminal_user)
    monkeypatch.setattr(terminal_views.terminal_sql, "translate", lambda question: "DELETE FROM core_location")
    token = terminal_post(client, "query", query="delete").json()["token"]
    TerminalPending.objects.update(sql="DELETE FROM auth_user")
    before = list(get_user_model().objects.values("pk", "username"))
    assert terminal_post(client, "confirm", token=token).status_code == 400
    assert list(get_user_model().objects.values("pk", "username")) == before
    assert not TerminalPending.objects.exists()


def test_enqueued_preparation_build_and_owned_status(client, portal_user, logged_in, web_runtime, monkeypatch):
    from django.contrib.auth import get_user_model
    from web.jobs import claim_next
    from web.job_worker import run_claimed
    from web.models import BackgroundJob, QuotaReservation

    payload = {'prompt': 'Library with catalog entries', 'theme': 'midnight'}
    headers = {'HTTP_IDEMPOTENCY_KEY': 'a' * 32}
    prepared = client.post('/generate/', payload, **headers)
    assert prepared.status_code == 202
    info = prepared.json()
    assert info['status'] == 'queued' and info['job_url'].startswith('/jobs/')
    assert client.post('/generate/', payload, **headers).json()['job_id'] == info['job_id']
    assert BackgroundJob.objects.filter(owner=portal_user).count() == 1
    assert QuotaReservation.objects.filter(owner=portal_user).count() == 1
    web_runtime.spec_generator.assert_not_called()
    assert client.get(info['status_url']).json()['status'] == 'queued'
    other = get_user_model().objects.create_user(username='other-owner', password='temporary-test-password')
    client.force_login(other)
    assert client.get(info['status_url']).status_code == 404
    assert client.get(info['job_url']).status_code == 404
    client.force_login(portal_user)
    job = claim_next()
    assert run_claimed(job, provider=web_runtime.spec_generator, output_root=web_runtime.root / 'worker-output')
    status = client.get(info['status_url']).json()
    assert status['status'] == 'succeeded' and status['next_url'].startswith('/drafts/')
    draft = job.draft
    draft.refresh_from_db()
    build = client.post(f'/drafts/{draft.pk}/build/', {'revision': draft.revision})
    assert build.status_code == 202
    build_info = build.json()
    assert client.post(f'/drafts/{draft.pk}/build/', {'revision': draft.revision}).status_code == 409
    claimed = claim_next()
    assert run_claimed(claimed)
    finished = client.get(build_info['status_url']).json()
    assert finished['status'] == 'succeeded' and finished['next_url'].startswith('/builds/')
    claimed.refresh_from_db()
    assert client.get(f'/download/{claimed.result_id}/zip/').status_code == 200
    assert QuotaReservation.objects.filter(owner=portal_user).count() == 1
    assert client.get('/history/').status_code == 200


def test_advanced_business_portal_pipeline_and_saved_revision(client, logged_in, web_runtime, tmp_path):
    """Exercise routing through provider data to the actual saved-revision package."""
    import io
    import zipfile
    from web.jobs import claim_next
    from web.job_worker import run_claimed

    raw = json.loads((_ROOT / 'examples' / 'business_operations_manager.json').read_text(encoding='utf-8'))

    class LocalProvider:
        name = 'local_fake'
        model = 'test-model'
        last_tokens = None
        calls = []

        def generate(self, *args, **kwargs):
            self.calls.append({})
            return json.dumps(raw)

    class UnavailableNLP:
        ready = False
        ner_ready = False

    provider = LocalProvider()
    errors = []

    def prepare_spec(*, prompt, theme):
        try:
            return _real_generate_spec(prompt, theme, nlp=UnavailableNLP(), providers=[provider], blueprints={},
                                       cache_dir=tmp_path / 'cache', candidates_dir=tmp_path / 'candidates',
                                       stats_file=tmp_path / 'stats.jsonl')
        except Exception as exc:
            errors.append(repr(exc))
            raise

    response = client.post('/generate/', {'prompt': 'Manage purchasing and warehouse stock, sales, and partial payments. Receive purchases to increase stock, confirm sales to reduce stock, and prevent payments exceeding the outstanding amount.', 'theme': raw['theme']},
                           HTTP_IDEMPOTENCY_KEY='e' * 32)
    assert response.status_code == 202
    assert run_claimed(claim_next(), provider=prepare_spec, output_root=tmp_path / 'output'), errors
    job_status = client.get(response.json()['status_url']).json()
    assert job_status['status'] == 'succeeded'
    from web.models import SpecDraft
    draft = SpecDraft.objects.get(pk=int(job_status['next_url'].strip('/').split('/')[-1]))
    assert len(provider.calls) == 1 and draft.spec['reports']
    from generator.spec_schema import AppSpec
    assert AppSpec.model_validate(draft.spec) == AppSpec.model_validate(raw)
    assert draft.original_prompt.startswith('Manage purchasing')
    preview = client.get(f'/drafts/{draft.pk}/preview/', {'role': 'inventory'})
    assert preview.status_code == 200 and preview['Cache-Control'] == 'private, no-store'
    assert b'Illustrative preview of saved revision' in preview.content
    assert b'id="preview-StockBalance"' in preview.content
    assert b'id="preview-Payment"' not in preview.content
    assert client.get(f'/drafts/{draft.pk}/preview/', {'role': 'invalid'}).status_code == 404
    from django.contrib.auth import get_user_model
    other = get_user_model().objects.create_user(username='preview-foreign-owner')
    other_client = Client()
    other_client.force_login(other)
    assert other_client.get(f'/drafts/{draft.pk}/preview/').status_code == 404

    from web.requirements import draft_requirements
    assert any(row['category'] == 'unverified' and row['status'] == 'not_automatically_verified' for row in draft_requirements(draft))
    review_url = job_status['next_url']
    assert client.get(review_url).status_code == 200
    edited = dict(draft.spec)
    edited['app_name'] = 'ReviewedBusiness'
    saved = client.post(review_url, {'revision': draft.revision, 'spec_json': json.dumps(edited)})
    assert saved.status_code == 302
    draft.refresh_from_db()
    assert draft.revision == 2 and draft.spec['app_name'] == 'ReviewedBusiness'
    assert b'ReviewedBusiness' in client.get(review_url).content
    build = client.post(f'/drafts/{draft.pk}/build/', {'revision': draft.revision})
    assert build.status_code == 202
    claimed = claim_next()
    assert run_claimed(claimed)
    claimed.refresh_from_db()
    assert claimed.result.draft_revision == draft.revision and len(provider.calls) == 1
    assert client.get(f'/builds/{claimed.result_id}/').status_code == 200
    archive_response = client.get(f'/download/{claimed.result_id}/zip/')
    assert archive_response['Cache-Control'] == 'private, no-store'
    with zipfile.ZipFile(io.BytesIO(b''.join(archive_response.streaming_content))) as archive:
        names = archive.namelist()
        assert any(name.endswith('/core/migrations/0001_initial.py') for name in names)
        assert all(not name.startswith('/') and '..' not in pathlib.PurePosixPath(name).parts for name in names)
        assert not any(pathlib.PurePosixPath(name).name in {'.env', 'db.sqlite3'} for name in names)
        assert any(name.startswith('ReviewedBusiness/') for name in names)
    pdf = client.get(f'/download/{claimed.result_id}/pdf/')
    assert pdf['Cache-Control'] == 'private, no-store'
    assert b''.join(pdf.streaming_content).startswith(b'%PDF')
    assert b'ReviewedBusiness' in client.get('/history/').content
    draft.refresh_from_db()
    assert claimed.result.built_spec == draft.spec
    edited = dict(draft.spec, app_name='RevisedBusiness')
    purchase = next(entity for entity in edited['entities'] if entity['name'] == 'Purchase')
    purchase['fields'] = list(reversed(purchase['fields']))
    saved = client.post(review_url, {'revision': draft.revision, 'spec_json': json.dumps(edited)})
    assert saved.status_code == 302
    comparison = client.get(f'/drafts/{draft.pk}/compare/')
    assert comparison.status_code == 200
    draft.refresh_from_db()
    assert draft.revision == 3 and claimed.result.draft_revision == 2
    assert b'rev 3 vs built rev 2' in comparison.content
    assert b'Changed app name' in comparison.content
    assert b'Changed field order on Purchase' in comparison.content
    assert other_client.get(f'/drafts/{draft.pk}/compare/').status_code == 404



def test_status_client_stops_polling_terminal_and_failure_states():
    import shutil
    import subprocess
    import sys
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is not installed')
    result = subprocess.run([node, str(_ROOT / 'tests' / 'job_client_checks.js'),
                             str(_ROOT / 'web' / 'static' / 'web' / 'js' / 'job_status.js')],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr


def test_async_enqueue_failure_rolls_back_draft_and_reservation(client, portal_user, logged_in, web_runtime, monkeypatch):
    from django.db import OperationalError
    from web.models import BackgroundJob, SpecDraft, QuotaReservation
    def fail(*args, **kwargs):
        raise OperationalError('synthetic database busy')
    monkeypatch.setattr(BackgroundJob.objects, 'create', fail)
    response = client.post('/generate/', {'prompt': 'Library records', 'theme': 'midnight'}, HTTP_IDEMPOTENCY_KEY='b' * 32)
    assert response.status_code == 503
    assert not SpecDraft.objects.filter(owner=portal_user).exists()
    assert not QuotaReservation.objects.filter(owner=portal_user).exists()
    web_runtime.spec_generator.assert_not_called()


def test_async_failure_releases_preparation_quota_once(client, portal_user, logged_in, web_runtime):
    from web.jobs import claim_next, publish_failure
    from web.job_worker import run_claimed
    from web.models import QuotaReservation
    response = client.post('/generate/', {'prompt': 'Library records', 'theme': 'midnight'}, HTTP_IDEMPOTENCY_KEY='c' * 32)
    assert response.status_code == 202
    assert QuotaReservation.objects.filter(owner=portal_user).count() == 1
    job = claim_next()
    def fake_failure(**kwargs):
        raise RuntimeError('synthetic provider failure')
    assert not run_claimed(job, provider=fake_failure)
    assert not QuotaReservation.objects.filter(owner=portal_user).exists()
    assert not publish_failure(job.pk, job.claim_token, 'SPEC_GENERATION_FAILED')
    assert client.get(response.json()['status_url']).json()['status'] == 'failed'


def test_async_build_failure_keeps_reservation_for_retry(client, portal_user, owned_draft, logged_in, monkeypatch, web_runtime):
    from web.jobs import claim_next
    import web.job_worker as worker
    from web.models import QuotaReservation
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert response.status_code == 202
    assert QuotaReservation.objects.filter(owner=portal_user, draft=owned_draft).exists()
    def fail(*args, **kwargs):
        raise RuntimeError('synthetic build failure')
    monkeypatch.setattr(worker, 'generate_project', fail)
    assert not worker.run_claimed(claim_next(), output_root=web_runtime.root / 'worker-output')
    assert client.get(response.json()['status_url']).json()['status'] == 'failed'
    assert QuotaReservation.objects.filter(owner=portal_user, draft=owned_draft).count() == 1
    again = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert again.status_code == 202
    assert QuotaReservation.objects.filter(owner=portal_user, draft=owned_draft).count() == 1


@pytest.mark.usefixtures('logged_in')
def test_download_rejects_outside_paths_and_cross_build_paths(client, portal_user, owned_draft, tmp_path, monkeypatch):
    from web.models import BackgroundJob, GenerationRequest

    root = tmp_path / 'artifacts'
    root.mkdir()
    monkeypatch.setattr(settings, 'MEDIA_ROOT', root)
    client.force_login(portal_user)
    record = GenerationRequest.objects.create(owner=portal_user, draft=owned_draft, status='completed', app_name='ExampleApp')
    job = BackgroundJob.objects.create(owner=portal_user, draft=owned_draft, result=record,
                                       status='succeeded', operation='build', revision=1, published_attempt='a' * 32)
    package = root / f'job-{job.pk}-{"a" * 32}' / 'package'
    package.mkdir(parents=True)
    allowed = package / 'app.zip'
    allowed.write_bytes(b'allowed')
    record.zip_path = str(allowed)
    record.save(update_fields=['zip_path'])
    url = f'/download/{record.pk}/zip/'
    response = client.get(url)
    assert response.status_code == 200 and b''.join(response.streaming_content) == b'allowed'
    outside_dir = tmp_path / 'outside-files'
    outside_dir.mkdir()
    outside = outside_dir / 'out.zip'
    outside.write_bytes(b'outside')
    cross_build = root / f'job-{job.pk + 1}-{"b" * 32}' / 'package' / 'app.zip'
    cross_build.parent.mkdir(parents=True)
    cross_build.write_bytes(b'wrong build')
    previous_attempt = root / f'job-{job.pk}-{"c" * 32}' / 'package' / 'app.zip'
    previous_attempt.parent.mkdir(parents=True)
    previous_attempt.write_bytes(b'wrong attempt')
    for path in (outside, cross_build, previous_attempt):
        record.zip_path = str(path)
        record.save(update_fields=['zip_path'])
        assert client.get(url).status_code == 410
        assert client.get(f'/download/{record.pk}/windows/').status_code == 410
    import os
    link = package / 'linked'
    if os.name == 'nt':
        import subprocess
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(outside_dir)], check=True, capture_output=True, timeout=10)
    else:
        link.symlink_to(outside_dir, target_is_directory=True)
    from web.artifacts import contained_path
    assert contained_path(root, link / outside.name) is None


@pytest.mark.usefixtures('logged_in')
def test_worker_completed_download_missing_expired_and_other_owner(client, portal_user, web_runtime):
    from django.contrib.auth import get_user_model
    response, job = _prepare_and_build(client, {'prompt': 'Library', 'theme': 'forest'}, web_runtime)
    assert response.status_code == 202 and job.status == 'succeeded'
    record = job.result
    url = f'/download/{record.pk}/zip/'
    download = client.get(url)
    assert download.status_code == 200 and b''.join(download.streaming_content).startswith(b'PK')
    from web.models import GenerationRequest
    unclaimed = GenerationRequest.objects.create(owner=None, client_ip='127.0.0.1', prompt='legacy', theme='forest',
        status='completed', zip_path=record.zip_path, pdf_path=record.pdf_path)
    assert client.get(f'/download/{unclaimed.pk}/zip/').status_code == 404
    other = get_user_model().objects.create_user(username='download-intruder')
    client.force_login(other)
    assert client.get(url).status_code == 404
    client.force_login(portal_user)
    pathlib.Path(record.zip_path).unlink()
    missing = client.get(url)
    assert missing.status_code == 410 and missing.json()['error_code'] == 'ARTIFACT_MISSING'
    client.session.flush()
    assert client.get(f'/download/{record.pk}/pdf/').status_code == 302


@pytest.mark.usefixtures('logged_in')
def test_worker_default_output_uses_configured_private_root(client, owned_draft, monkeypatch, web_runtime):
    from web.jobs import claim_next
    import web.job_worker as worker

    private_root = web_runtime.root / 'custom-private-artifacts'
    monkeypatch.setattr(settings, 'MEDIA_ROOT', private_root)

    def fake_generate(spec, output, *, base_dir):
        output.mkdir()
        return output

    def fake_package(spec, project, package_dir):
        package_dir.mkdir()
        zip_path, pdf_path = package_dir / 'app.zip', package_dir / 'guide.pdf'
        zip_path.write_bytes(b'private zip')
        pdf_path.write_bytes(b'private pdf')
        return {'zip_path': zip_path, 'pdf_path': pdf_path}

    monkeypatch.setattr(worker, 'generate_project', fake_generate)
    monkeypatch.setattr(worker, 'build_package', fake_package)
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert response.status_code == 202
    job = claim_next()
    assert worker.run_claimed(job)
    job.refresh_from_db()
    assert pathlib.Path(job.result.zip_path).is_relative_to(private_root)
    assert pathlib.Path(job.result.pdf_path).is_relative_to(private_root)
    download = client.get(f'/download/{job.result_id}/zip/')
    assert download.status_code == 200 and b''.join(download.streaming_content) == b'private zip'


@pytest.mark.usefixtures('logged_in')
def test_failed_worker_build_has_no_download(client, owned_draft, monkeypatch, web_runtime):
    import web.job_worker as worker
    monkeypatch.setattr(worker, 'build_package', Mock(side_effect=OSError('synthetic')))
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    job = _execute_job(client, response, web_runtime)
    assert job.status == 'failed' and job.result.status == 'failed'
    assert client.get(f'/download/{job.result_id}/zip/').status_code == 404
    assert client.get(response.json()['status_url']).json()['status'] == 'failed'


@pytest.mark.usefixtures('logged_in')
def test_post_handlers_never_execute_provider_or_generation(client, owned_draft, web_runtime):
    with patch('web.job_worker.generate_project', side_effect=AssertionError('HTTP rendered project')) as render, \
         patch('web.job_worker.build_package', side_effect=AssertionError('HTTP packaged project')) as package:
        prepared = _enqueue_preparation(client, {'prompt': 'Library', 'theme': 'forest'})
        assert prepared.status_code == 202
        build = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
        assert build.status_code == 202
        web_runtime.spec_generator.assert_not_called()
        render.assert_not_called()
        package.assert_not_called()


def test_shared_portal_shell_renders_for_guest_and_signed_in_user(client, portal_user):
    guest = client.get("/accounts/login/")
    assert guest.status_code == 200
    assert b'<body class="portal-ui">' in guest.content
    assert b'web/css/web.css' in guest.content
    assert b'web/css/portal-ui.css' not in guest.content
    assert b'web/css/glass.css' not in guest.content
    assert b'Skip to main content' in guest.content
    assert b'Log in' in guest.content

    client.force_login(portal_user)
    history = client.get('/history/')
    assert history.status_code == 200
    assert b'<body class="portal-ui">' in history.content
    assert b'web/css/web.css' in history.content
    assert b'web/css/portal-ui.css' not in history.content
    assert b'portal-owner' in history.content
    assert b'Log out' in history.content


def test_history_react_shell_assets_are_collected_and_fallback_remains(client, portal_user, web_runtime):
    from django.contrib.staticfiles import finders
    from django.test import override_settings

    client.force_login(portal_user)
    response = client.get('/history/')
    assert response.status_code == 200
    assert b'id="portal-react-shell"' in response.content
    assert b'web/react/portal.js' in response.content
    assert b'web/react/portal.css' in response.content
    assert b'class="app-header app-header--glass"' in response.content
    assert b'name="csrfmiddlewaretoken"' in response.content
    assert finders.find('web/react/portal.js')
    assert finders.find('web/react/portal.css')
    assert finders.find('web/marketing/marketing.js')
    assert finders.find('web/marketing/marketing.css')
    destination = web_runtime.root / 'collected-react-test'
    with override_settings(STATIC_ROOT=destination):
        call_command('collectstatic', interactive=False, verbosity=0)
    assert (destination / 'web/react/portal.js').is_file()
    assert (destination / 'web/react/portal.css').is_file()
    assert (destination / 'web/marketing/marketing.js').is_file()
    assert (destination / 'web/marketing/marketing.css').is_file()


def test_react_home_and_account_mounts_preserve_native_forms(client, portal_user):
    guest = client.get('/')
    assert b'id="portal-react-home"' not in guest.content
    client.force_login(portal_user)
    home = client.get('/workbench/')
    assert b'id="portal-react-home"' in home.content
    assert b'id="portal-home-fallback"' in home.content
    assert b'name="preparation_key"' in home.content
    assert b'name="csrfmiddlewaretoken"' in home.content
    for path in ('/accounts/login/', '/accounts/signup/'):
        response = client.get(path)
        assert b'id="portal-react-account"' in response.content
        assert b'class="auth-form"' in response.content
        assert b'name="csrfmiddlewaretoken"' in response.content


@pytest.mark.usefixtures('logged_in')
def test_review_react_mount_exposes_server_blocker_and_preserves_controls(client, owned_draft):
    owned_draft.original_prompt = 'Remove Book.'
    owned_draft.save(update_fields=['original_prompt'])
    response = client.get(f'/drafts/{owned_draft.pk}/')
    assert response.status_code == 200
    assert b'id="portal-react-review"' in response.content
    assert b'data-can-build="false"' in response.content
    assert b'data-requirement-status="ambiguous"' in response.content
    assert b'id="spec-json"' in response.content
    assert b'id="design-filter"' in response.content
    assert b'id="build-btn"' in response.content
    assert client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision}).status_code == 409


def test_job_status_skeleton_is_opted_in_without_hiding_server_fallback(client, portal_user, owned_draft):
    from web.models import BackgroundJob
    client.force_login(portal_user)
    job = BackgroundJob.objects.create(owner=portal_user, draft=owned_draft, operation='prepare', revision=owned_draft.revision)
    page = client.get(f'/jobs/{job.id}/')
    assert page.status_code == 200
    assert b'data-initial-pending="true"' in page.content
    assert b'id="portal-status-skeleton"' in page.content
    assert b'web/react/portal.js' in page.content
    assert b'id="job-status"' in page.content


def test_blueprint_timeline_cleanup():
    if not (_ROOT / 'web/frontend/node_modules/typescript').is_dir():
        pytest.skip('Install the portal frontend dependencies to test its timeline')
    import shutil
    import subprocess
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is not installed')
    result = subprocess.run([node, str(_ROOT / 'tests' / 'blueprint_client_checks.cjs'),
                             str(_ROOT / 'web/frontend/src/blueprint.ts')],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize('page', ['about', 'help', 'privacy', 'terms'])
def test_public_information_pages_and_footer(client, page):
    response = client.get(f'/{page}/')
    assert response.status_code == 200
    assert f'data-page="{page}"'.encode() in response.content
    assert b'web/react/portal.js' in response.content
    for target in ('about', 'help', 'privacy', 'terms'):
        assert f'href="/{target}/"'.encode() in response.content


def test_terminal_react_mount_preserves_server_controls(client, terminal_user):
    client.force_login(terminal_user)
    response = client.get('/sql/')
    assert response.status_code == 200
    assert b'id="portal-react-terminal"' in response.content
    assert b'id="portal-terminal-fallback"' in response.content
    assert b'id="sql-confirmation"' in response.content
    assert b'name="csrfmiddlewaretoken"' in response.content


def test_marketing_routes_workbench_login_and_history(client, portal_user, owned_draft):
    for path in ('/', '/product/'):
        response = client.get(path)
        assert response.status_code == 200
        assert b'id="marketing-root"' in response.content
        assert b'data-workbench="/workbench/"' in response.content
        assert b'data-login="/accounts/login/?next=/workbench/"' in response.content
        assert b'web/marketing/marketing.js' in response.content
    redirect = client.get('/workbench/')
    assert redirect.status_code == 302
    assert redirect.url == '/accounts/login/?next=/workbench/'
    login = client.post('/accounts/login/?next=/workbench/', {'username': portal_user.username, 'password': 'Portal-check-9!bR'})
    assert login.status_code == 302 and login.url == '/workbench/'
    workbench = client.get(login.url)
    assert workbench.status_code == 200 and b'id="portal-react-home"' in workbench.content
    assert b'href="/" class="brand-logo"' in workbench.content
    assert b'href="/workbench/" class="nav-link' in workbench.content
    owned_draft.state = 'built'
    owned_draft.save(update_fields=['state'])
    history = client.get('/history/')
    assert history.status_code == 200
    assert f'/drafts/{owned_draft.pk}/'.encode() in history.content
    assert client.get(f'/drafts/{owned_draft.pk}/').status_code == 200


def _react_screen_payload(response):
    import re
    match = re.search(r'<script id="portal-screen-data" type="application/json">(.*?)</script>', response.content.decode(), re.S)
    assert match is not None
    return json.loads(match.group(1))


@pytest.mark.usefixtures('logged_in')
def test_react_review_payload_tracks_validation_and_blocking(client, owned_draft):
    owned_draft.original_prompt = 'Remove Book.'
    owned_draft.save(update_fields=['original_prompt'])
    url = f'/drafts/{owned_draft.pk}/'
    data = _react_screen_payload(client.get(url))
    assert data['revision'] == owned_draft.revision
    assert data['can_build'] is False
    assert any(row['status'] == 'ambiguous' for row in data['requirements'])
    assert data['design']['tables']
    response = client.post(url, {'revision': owned_draft.revision, 'spec_json': '{bad'})
    assert response.status_code == 400
    data = _react_screen_payload(response)
    assert data['errors'] and data['editor'] == '{bad'
    assert client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision}).status_code == 409


@pytest.mark.usefixtures('logged_in')
def test_workbench_first_run_and_real_starters(client, owned_draft, portal_user):
    from web.models import SpecDraft
    owned_draft.delete()
    first = client.get('/workbench/')
    assert b'data-first-run="true"' in first.content
    for title in (b'Library', b'Inventory', b'Leave Approval'):
        assert title in first.content
    SpecDraft.objects.create(owner=portal_user, original_prompt='Example', selected_theme='forest', state='preparing', client_ip='127.0.0.1')
    assert b'data-first-run="false"' in client.get('/workbench/').content


def test_review_blocks_unsupported_partial_receipts(client, portal_user, owned_draft):
    from web.requirements import draft_requirements
    client.force_login(portal_user)
    owned_draft.spec = json.loads((_ROOT / 'examples/business_operations_manager.json').read_text(encoding='utf-8'))
    owned_draft.original_prompt = 'Manage purchasing, warehouse stock, sales and partial payments. Support partial receipts.'
    owned_draft.save()
    row = next(row for row in draft_requirements(owned_draft) if row['category'] == 'partial_receipt')
    assert row['status'] == 'unsupported'
    page = client.get(f'/drafts/{owned_draft.pk}/')
    assert page.status_code == 200 and b'Partial receipts or deliveries cannot be represented' in page.content
    response = client.post(f'/drafts/{owned_draft.pk}/build/', {'revision': owned_draft.revision})
    assert response.status_code == 409 and response.json()['error_code'] == 'REQUIREMENTS_UNRESOLVED'


def test_google_exchange_error_shows_safe_category(client, monkeypatch):
    from urllib.parse import parse_qs, urlsplit
    from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
    from allauth.socialaccount.providers.oauth2.client import OAuth2Error
    provider = dict(settings.SOCIALACCOUNT_PROVIDERS['google'])
    provider['APP'] = {'client_id': 'test-client', 'secret': 'test-secret'}
    monkeypatch.setattr(settings, 'SOCIALACCOUNT_PROVIDERS', {'google': provider})
    start = client.post('/accounts/google/login/', {'process': 'login'})
    state = parse_qs(urlsplit(start.url).query)['state'][0]
    with patch.object(GoogleOAuth2Adapter, 'get_access_token_data', side_effect=OAuth2Error('sensitive-provider-details')):
        response = client.get('/accounts/google/login/callback/', {'code': 'fake-code', 'state': state})
    assert response.status_code == 401
    assert b'Google did not accept the sign-in request' in response.content
    assert b'sensitive-provider-details' not in response.content
    assert '_auth_user_id' not in client.session


@pytest.mark.usefixtures('logged_in')
def test_windows_package_download_is_owner_only_and_expires(client, portal_user, web_runtime, monkeypatch):
    from django.contrib.auth import get_user_model
    from web.models import BackgroundJob
    import web.windows_package as windows
    def fake_build(project, output):
        (output / 'WebTestApp-Windows-x64.zip').write_bytes(b'synthetic windows archive')
        return 'ready'
    monkeypatch.setattr(windows, 'build_windows', fake_build)
    response = _enqueue_preparation(client, {'prompt':'library catalog', 'theme':'midnight'})
    prepared = _execute_job(client, response, web_runtime)
    draft = prepared.draft
    built = _execute_job(client, client.post(f'/drafts/{draft.pk}/build/', {'revision':draft.revision}), web_runtime)
    record = built.result
    path = f'/download/{record.pk}/windows/'
    page = client.get(f'/builds/{record.pk}/')
    assert b'Windows Application ZIP' in page.content and b'Source Project ZIP' in page.content
    response = client.get(path)
    assert response.status_code == 200 and b''.join(response.streaming_content) == b'synthetic windows archive'
    assert response['Cache-Control'] == 'private, no-store'
    other = get_user_model().objects.create_user(username='windows-other')
    client.force_login(other)
    assert client.get(path).status_code == 404
    client.force_login(portal_user)
    (pathlib.Path(record.zip_path).parent / 'WebTestApp-Windows-x64.zip').unlink()
    assert client.get(path).status_code == 410
    assert b'has expired' in client.get(f'/builds/{record.pk}/').content


@pytest.mark.usefixtures('logged_in')
def test_windows_build_failure_does_not_remove_source_downloads(client, web_runtime, monkeypatch):
    import web.windows_package as windows
    monkeypatch.setattr(windows, 'build_windows', lambda project, output: 'failed')
    prepared = _execute_job(client, _enqueue_preparation(client, {'prompt':'library catalog', 'theme':'midnight'}), web_runtime)
    draft = prepared.draft
    built = _execute_job(client, client.post(f'/drafts/{draft.pk}/build/', {'revision':draft.revision}), web_runtime)
    page = client.get(f'/builds/{built.result_id}/')
    assert b'The Windows build failed' in page.content
    assert client.get(f'/download/{built.result_id}/zip/').status_code == 200
    assert client.get(f'/download/{built.result_id}/pdf/').status_code == 200
    assert client.get(f'/download/{built.result_id}/windows/').status_code == 410


def test_development_access_log_redacts_google_callback_query():
    import logging
    from web.apps import _OAuthCallbackLogFilter
    log_filter = _OAuthCallbackLogFilter()
    record = logging.LogRecord('django.server', logging.INFO, '', 0,
        '"%s" %s %s', ('GET /accounts/google/login/callback/?state=fake-state&code=fake-code HTTP/1.1', 302, 0), None)
    assert log_filter.filter(record)
    assert 'fake-code' not in record.getMessage() and 'fake-state' not in record.getMessage()
    assert '/accounts/google/login/callback/?[redacted]' in record.getMessage()
    ordinary = logging.LogRecord('django.server', logging.INFO, '', 0,
        '"%s" %s', ('GET /workbench/?page=2 HTTP/1.1', 200), None)
    assert log_filter.filter(ordinary) and 'page=2' in ordinary.getMessage()


@pytest.mark.parametrize('jwt_error, expected', [
    ('ExpiredSignatureError', b'invalid time'),
    ('ImmatureSignatureError', b'invalid time'),
    ('InvalidAudienceError', b'different client'),
    ('InvalidSignatureError', b'could not be verified'),
])
def test_google_verification_error_categories_are_safe(client, monkeypatch, jwt_error, expected):
    from urllib.parse import parse_qs, urlsplit
    from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
    from allauth.socialaccount.providers.oauth2.client import OAuth2Error
    import jwt
    provider = dict(settings.SOCIALACCOUNT_PROVIDERS['google'])
    provider['APP'] = {'client_id': 'test-client', 'secret': 'test-secret'}
    monkeypatch.setattr(settings, 'SOCIALACCOUNT_PROVIDERS', {'google': provider})
    def rejected(*args, **kwargs):
        try:
            raise getattr(jwt, jwt_error)('sensitive-token-detail')
        except jwt.InvalidTokenError as exc:
            raise OAuth2Error('internal detail') from exc
    monkeypatch.setattr(GoogleOAuth2Adapter, 'get_access_token_data', lambda *a, **kw: {'access_token': 'fake', 'id_token': 'fake'})
    monkeypatch.setattr('web.google_oauth.jwt.get_unverified_header', lambda token: {'alg': 'RS256'})
    monkeypatch.setattr('web.google_oauth._verify_and_decode', rejected)
    start = client.post('/accounts/google/login/', {'process': 'login'})
    state = parse_qs(urlsplit(start.url).query)['state'][0]
    response = client.get('/accounts/google/login/callback/', {'code': 'fake', 'state': state})
    assert response.status_code == 401
    assert expected in response.content
    assert b'sensitive-token-detail' not in response.content
    assert '_auth_user_id' not in client.session

def test_google_settings_prevents_disconnect_of_last_sign_in_method(client, portal_user, monkeypatch):
    from allauth.socialaccount.models import SocialAccount
    from django.urls import reverse

    provider = dict(settings.SOCIALACCOUNT_PROVIDERS['google'])
    provider['APP'] = {'client_id': 'test-client', 'secret': 'test-secret'}
    monkeypatch.setattr(settings, 'SOCIALACCOUNT_PROVIDERS', {'google': provider})
    portal_user.set_unusable_password()
    portal_user.save(update_fields=['password'])
    client.force_login(portal_user)
    account = SocialAccount.objects.create(user=portal_user, provider='google', uid='only-login')
    response = client.get(reverse('link_google'))
    assert b'Google is connected' in response.content
    response = client.post(reverse('socialaccount_connections'), {'account': account.pk})
    assert response.status_code == 200
    assert b'Disconnect selected account' in response.content
    assert SocialAccount.objects.filter(pk=account.pk).exists()



def test_google_settings_disconnects_only_current_users_connection(client, portal_user, monkeypatch):
    from allauth.socialaccount.models import SocialAccount
    from django.contrib.auth import get_user_model
    from django.urls import reverse

    provider = dict(settings.SOCIALACCOUNT_PROVIDERS['google'])
    provider['APP'] = {'client_id': 'test-client', 'secret': 'test-secret'}
    monkeypatch.setattr(settings, 'SOCIALACCOUNT_PROVIDERS', {'google': provider})
    client.force_login(portal_user)
    own = SocialAccount.objects.create(user=portal_user, provider='google', uid='own-connection')
    other_user = get_user_model().objects.create_user(username='other-connection-owner')
    other = SocialAccount.objects.create(user=other_user, provider='google', uid='other-connection')
    url = reverse('socialaccount_connections')
    assert client.post(url, {'account': other.pk}).status_code == 200
    with patch('web.social_auth.PortalSocialAccountAdapter.send_notification_mail'):
        response = client.post(url, {'account': own.pk})
    assert response.status_code == 302
    assert SocialAccount.objects.filter(pk=other.pk).exists()
    assert not SocialAccount.objects.filter(pk=own.pk).exists()
    assert b'Google is connected' not in client.get(reverse('link_google')).content



def test_google_connections_with_missing_provider_config_shows_guidance(client, portal_user, monkeypatch):
    from allauth.socialaccount.models import SocialAccount
    from django.urls import reverse

    monkeypatch.setattr(settings, 'SOCIALACCOUNT_PROVIDERS', {'google': {}})
    monkeypatch.setattr(settings, 'GOOGLE_SIGNIN_ENABLED', False)
    client.force_login(portal_user)
    account = SocialAccount.objects.create(user=portal_user, provider='google', uid='disabled-provider')
    url = reverse('socialaccount_connections')
    for response in (client.get(url), client.post(url, {'account': account.pk})):
        assert response.status_code == 503
        assert b'Managing the connection is temporarily unavailable' in response.content
    assert SocialAccount.objects.filter(pk=account.pk).exists()


def test_error_pages_render_html_and_json_safely(client, monkeypatch):
    from django.test import RequestFactory
    from web import errors

    assert settings.CSRF_FAILURE_VIEW == 'web.errors.csrf_failure'

    rf = RequestFactory()
    cases = [
        (errors.bad_request, 400, (rf.get('/bad/'), Exception('bad')), b'400'),
        (errors.permission_denied, 403, (rf.get('/denied/'), Exception('denied')), b'403'),
        (errors.csrf_failure, 403, (rf.post('/post/'), 'Bad CSRF token'), b'403'),
        (errors.page_not_found, 404, (rf.get('/missing/'), Exception('missing')), b'404'),
        (errors.rate_limited_response, 429, (rf.post('/accounts/login/'),), b'429'),
        (errors.server_error, 500, (rf.get('/boom/'),), b'500'),
    ]
    for handler, expected_status, args, expected_code in cases:
        html_res = handler(*args)
        assert html_res.status_code == expected_status
        assert b'text/html' in html_res['Content-Type'].encode()
        assert expected_code in html_res.content
        assert b'Anuvadak' in html_res.content

    json_404 = errors.page_not_found(rf.get('/api/missing/', HTTP_ACCEPT='application/json'), Exception('missing'))
    assert json_404.status_code == 404
    assert json.loads(json_404.content)['error_code'] == 'NOT_FOUND'

    json_429 = errors.rate_limited_response(rf.post('/generate/', HTTP_ACCEPT='application/json'))
    assert json_429.status_code == 429
    assert json.loads(json_429.content)['error_code'] == 'RATE_LIMITED'

    monkeypatch.setattr(settings, 'DEBUG', False)
    not_found = client.get('/nonexistent-anuvadak-route/')
    assert not_found.status_code == 404
    assert b'Page Not Found' in not_found.content


def test_password_reset_templates_use_anuvadak_auth_shell(client):
    response = client.get('/accounts/password/reset/')
    assert response.status_code == 200
    assert b'auth-card' in response.content
    assert b'/static/web/images/anuvadak-wordmark.svg' in response.content
    assert b'Reset your password' in response.content
    assert b'name="csrfmiddlewaretoken"' in response.content


def test_draft_preview_and_comparison_share_portal_shell(client, portal_user, owned_draft):
    client.force_login(portal_user)
    preview = client.get(f'/drafts/{owned_draft.pk}/preview/')
    assert preview.status_code == 200
    assert b'web/css/web.css' in preview.content
    assert b'anuvadak-wordmark.svg' in preview.content

    compare = client.get(f'/drafts/{owned_draft.pk}/compare/')
    assert compare.status_code == 200
    assert b'web/css/web.css' in compare.content
    assert b'anuvadak-wordmark.svg' in compare.content

@pytest.mark.usefixtures('logged_in')
def test_windows_runner_publishes_only_the_active_claim(client, portal_user, web_runtime, monkeypatch):
    import hashlib
    import web.windows_runner as runner

    token = 'synthetic-runner-token'
    monkeypatch.setattr(runner, 'configured_digest', lambda: hashlib.sha256(token.encode()).hexdigest())
    monkeypatch.setattr(runner, 'sys', type('LinuxHost', (), {'platform': 'linux'}))
    monkeypatch.setattr('web.windows_package.build_windows', lambda *args: 'unavailable')
    monkeypatch.setattr(runner, '_validate_archive', lambda *args: None)
    prepared = _execute_job(client, _enqueue_preparation(client, {'prompt': 'library catalog', 'theme': 'midnight'}), web_runtime)
    draft = prepared.draft
    built = _execute_job(client, client.post(f'/drafts/{draft.pk}/build/', {'revision': draft.revision}), web_runtime)
    result = built.result_id
    assert b'Windows packaging is queued' in client.get(f'/builds/{result}/').content
    assert client.post('/internal/windows/claim/').status_code == 403
    auth = {'HTTP_AUTHORIZATION': f'Bearer {token}'}
    claim = client.post('/internal/windows/claim/', **auth).json()
    assert client.post('/internal/windows/claim/', **auth).status_code == 204
    source = f"/internal/windows/{claim['id']}/source/"
    assert client.get(source, **auth).status_code == 404
    auth['HTTP_X_BUILD_CLAIM'] = claim['claim']
    response = client.get(source, **auth)
    assert response.status_code == 200
    assert b"PK" == b"".join(response.streaming_content)[:2]
    finish = f"/internal/windows/{claim['id']}/finish/"
    assert client.post(finish, b'invalid zip', content_type='application/zip', **auth).status_code == 422
    import io
    import zipfile

    payload = io.BytesIO()
    with zipfile.ZipFile(payload, 'w') as archive:
        archive.writestr('test.txt', 'synthetic package')
    assert client.post(finish, payload.getvalue(), content_type='application/zip', **auth).status_code == 204
    assert client.post(finish, payload.getvalue(), content_type='application/zip', **auth).status_code == 409
    assert client.get(f'/download/{result}/zip/').status_code == 200
    assert client.get(f'/download/{result}/windows/').status_code == 200
