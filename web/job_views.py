"""Asynchronous portal endpoints: enqueue only, no provider or build work."""
from __future__ import annotations

import json
import re

from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, OperationalError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from generator.spec_schema import VALID_THEMES
from generator.llm import _PUBLIC_SPEC_ERRORS
from generator.prompt_language import LOCALES
from generator.access_requirements import AccessRequirementError, CLINIC_ERROR, SENSITIVE_ACCESS
from django.conf import settings
from web.models import BackgroundJob, GenerationRequest, SpecDraft
from web.jobs import AdmissionBusy, check_admission
from web.quota import reserve, QuotaBusy
from web.rate_limit import check_preparation_rate_limit, check_rate_limit, get_client_ip
from web.views import _authentication_error, _account_limit_error, _limit_error, _quota_busy, _draft_conflict


class NoAllowance(Exception):
    pass


class IpLimitReached(Exception):
    pass


def _queued(job):
    return JsonResponse({'success': True, 'job_id': job.pk, 'status': job.status,
                         'job_url': reverse('background_job', kwargs={'job_id': job.pk}),
                         'status_url': reverse('background_job_status', kwargs={'job_id': job.pk})}, status=202)


def _body(request):
    return json.loads(request.body) if request.content_type == 'application/json' else request.POST


def _replay_preparation(owner, key, prompt, locale, theme, sensitive):
    existing = BackgroundJob.objects.filter(owner=owner, request_key=key).select_related('draft').first()
    if not existing:
        return None
    draft = existing.draft
    if (existing.operation != 'prepare' or draft.original_prompt != prompt or draft.selected_theme != theme
            or draft.prompt_locale != locale or (SENSITIVE_ACCESS in (draft.access_requirements or [])) != sensitive):
        return JsonResponse({'success': False, 'error': 'This request key was already used.'}, status=409)
    return _queued(existing)


@require_POST
def prepare(request):
    error = _authentication_error(request)
    if error:
        return error
    try:
        data = _body(request)
        prompt = data.get('prompt', '')
        locale = data.get('locale', 'en')
        theme = data.get('theme', 'midnight').strip()
        sensitive = data.get('sensitive_data', False)
        key = request.headers.get('Idempotency-Key', '')
        if not key and request.content_type != 'application/json':
            key = data.get('preparation_key', '')
    except (ValueError, AttributeError, TypeError, RecursionError):
        return JsonResponse({'success': False, 'error': 'Invalid request body'}, status=400)
    if not isinstance(prompt, str) or not prompt.strip():
        return JsonResponse({'success': False, 'error': 'Please describe the application you want to build.'}, status=400)
    if len(prompt) > 8000:
        return JsonResponse({'success': False, 'error': 'Please use at most 8000 characters.'}, status=400)
    if not isinstance(locale, str) or locale not in LOCALES:
        return JsonResponse({'success': False, 'error': 'Choose a supported input language.'}, status=400)
    if locale != 'en' and getattr(settings, 'APPFORGE_PROMPT_NORMALIZATION', 'disabled') != 'provider':
        return JsonResponse({'success': False, 'error': 'Interpretation for this language is not configured. Use English or contact the operator.'}, status=503)
    if theme not in VALID_THEMES:
        return JsonResponse({'success': False, 'error': f'Invalid theme. Must be one of: {sorted(VALID_THEMES)}'}, status=400)
    if not isinstance(sensitive, bool) and not (sensitive == 'yes' and request.content_type != 'application/json'):
        return JsonResponse({'success': False, 'error': 'Invalid sensitive data selection.'}, status=400)
    sensitive = bool(sensitive)
    if not re.fullmatch(r'[a-f0-9]{32}', key):
        return JsonResponse({'success': False, 'error': 'Reload the page before preparing a specification.'}, status=400)
    try:
        replay = _replay_preparation(request.user, key, prompt, locale, theme, sensitive)
        if replay is not None:
            return replay
        with transaction.atomic():
            # The insert acquires SQLite's writer lock. Admission also takes
            # the shared PostgreSQL advisory lock before counting usage.
            draft = SpecDraft.objects.create(owner=request.user, original_prompt=prompt, prompt_locale=locale,
                                            selected_theme=theme, client_ip=get_client_ip(request),
                                            access_requirements=[SENSITIVE_ACCESS] if sensitive else [])
            check_admission(request.user.pk)
            allowed, _, limit = check_preparation_rate_limit(request, exclude_draft=draft.pk)
            if not allowed:
                raise IpLimitReached(limit)
            if not reserve(draft):
                raise NoAllowance
            job = BackgroundJob.objects.create(owner=request.user, draft=draft, operation='prepare', revision=draft.revision, request_key=key)
    except (AdmissionBusy, IpLimitReached, NoAllowance, IntegrityError) as exc:
        replay = _replay_preparation(request.user, key, prompt, locale, theme, sensitive)
        if replay is not None:
            return replay
        if isinstance(exc, IpLimitReached):
            return _limit_error(exc.args[0])
        if isinstance(exc, AdmissionBusy):
            return JsonResponse({'success': False, 'error': 'The work queue is full. Please try again later.', 'error_code': 'QUEUE_BUSY'}, status=503)
        if isinstance(exc, NoAllowance):
            return _account_limit_error()
        return _draft_conflict()
    except (OperationalError, QuotaBusy):
        return _quota_busy()
    except Exception:
        return JsonResponse({'success': False, 'error': 'The preparation could not be queued.'}, status=500)
    return _queued(job)


@require_POST
def build(request, draft_id):
    error = _authentication_error(request)
    if error:
        return error
    draft = get_object_or_404(SpecDraft, pk=draft_id, owner=request.user)
    try:
        data = _body(request)
        revision = str(data.get('revision', ''))
    except (ValueError, AttributeError, TypeError, RecursionError):
        return JsonResponse({'success': False, 'error': 'Invalid request body'}, status=400)
    if revision != str(draft.revision) or draft.state not in {'ready', 'failed'}:
        return _draft_conflict()
    native_editor = request.content_type != 'application/json' and 'spec_json' in data
    if native_editor:
        # HTML forms submit textarea line breaks as CRLF.
        editor = data['spec_json'].replace('\r\n', '\n')
        if editor != json.dumps(draft.spec, indent=2):
            from web.views import _draft_review_response
            return _draft_review_response(request, draft, status=409, editor_json=editor,
                                          errors=['Save and validate your changes before building.'])
    try:
        from web.requirements import draft_requirements, blocks_build
        if draft.prompt_locale != 'en' and (not draft.interpreted_prompt or not draft.interpretation_confirmed):
            return JsonResponse({'success': False, 'error_code': 'INTERPRETATION_REVIEW_REQUIRED',
                                 'error': 'Review and confirm the interpreted requirements before building.'}, status=409)
        if blocks_build(draft_requirements(draft)):
            return JsonResponse({'success': False, 'error_code': 'REQUIREMENTS_UNRESOLVED',
                                 'error': 'Resolve or explicitly supersede the highlighted requirements before building.'}, status=409)
    except AccessRequirementError as exc:
        return JsonResponse({'success': False, 'error_code': 'PATIENT_ACCESS_REQUIRED', 'error': str(exc)}, status=409)
    except (ValueError, TypeError, RecursionError):
        # Keep the asynchronous contract for corrupt saved drafts: the fenced
        # worker revalidates before rendering and publishes a safe failure.
        pass
    try:
        with transaction.atomic():
            changed = SpecDraft.objects.filter(pk=draft.pk, owner=request.user, revision=draft.revision, state__in=['ready', 'failed']).update(
                state='building', error_message='', updated_at=timezone.now())
            if not changed:
                return _draft_conflict()
            check_admission(request.user.pk)
            allowed, _, limit = check_rate_limit(request)
            if not allowed:
                raise IpLimitReached(limit)
            if not reserve(draft):
                raise NoAllowance
            result = GenerationRequest.objects.create(owner=request.user, draft=draft, draft_revision=draft.revision,
                client_ip=get_client_ip(request), prompt=draft.original_prompt, theme=draft.selected_theme, status='pending')
            job = BackgroundJob.objects.create(owner=request.user, draft=draft, operation='build', revision=draft.revision, result=result)
    except AdmissionBusy:
        return JsonResponse({'success': False, 'error': 'The work queue is full. Please try again later.', 'error_code': 'QUEUE_BUSY'}, status=503)
    except NoAllowance:
        return _account_limit_error()
    except IpLimitReached as exc:
        return _limit_error(exc.args[0])
    except (OperationalError, QuotaBusy):
        return _quota_busy()
    except IntegrityError:
        return _draft_conflict()
    except Exception:
        return JsonResponse({'success': False, 'error': 'The build could not be queued.'}, status=500)
    if native_editor:
        return redirect('background_job', job_id=job.pk)
    return _queued(job)


@require_GET
def status(request, job_id):
    error = _authentication_error(request)
    if error:
        return error
    job = get_object_or_404(BackgroundJob.objects.select_related('draft', 'result'), pk=job_id, owner=request.user)
    data = {'success': True, 'status': job.status, 'operation': job.operation, 'attempts': job.attempts}
    if job.status == 'running' and job.error_code == 'WINDOWS_PACKAGING':
        data['message'] = 'Building the Windows application package when configured. This can take several minutes.'
    if job.status == 'succeeded':
        for key in ('tokens', 'token_accounting', 'usage_complete', 'latency'):
            if key in job.draft.usage:
                data[key] = job.draft.usage[key]
        if job.operation == 'prepare':
            data['next_url'] = reverse('draft_review', kwargs={'draft_id': job.draft_id})
        elif job.result_id:
            data['next_url'] = reverse('build_result', kwargs={'job_id': job.result_id})
    if job.status in {'failed', 'interrupted'}:
        data['error_code'] = job.error_code
        messages = {
            **_PUBLIC_SPEC_ERRORS,
            'INVALID_DATABASE_DESIGN': 'The database design is invalid: table names may collide or relationships may be missing.',
            'INVALID_SAVED_SPEC': 'The saved specification is invalid. Edit and save valid JSON before building.',
            'PATIENT_ACCESS_REQUIRED': CLINIC_ERROR,
            'REQUIREMENTS_UNRESOLVED': 'The saved requirements are unresolved. Review the draft before building.',
            'INTERPRETATION_FAILED': 'The requirements could not be interpreted reliably. Try a clearer prompt or write it in English.',
        }
        data['message'] = ('This work was interrupted. An administrator must review recovery.' if job.status == 'interrupted'
                           else messages.get(job.error_code, 'This work failed. Return to history to review or retry.'))
    response = JsonResponse(data)
    response['Cache-Control'] = 'private, no-store'
    return response


@require_GET
@login_required
def detail(request, job_id):
    job = get_object_or_404(BackgroundJob, pk=job_id, owner=request.user)
    response = render(request, 'web/job_detail.html', {'job': job})
    response['Cache-Control'] = 'private, no-store'
    return response
