from __future__ import annotations

import json
import logging
import os
import pathlib
import shutil
import tempfile
import time
import uuid
from typing import Any
from urllib.parse import urlencode

from pydantic import ValidationError

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import F
from django.http import FileResponse, Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from generator.engine import summarize
from generator.generate import generate_project
from generator.llm import SpecError, generate_spec
from generator.package import build_package
from generator.spec_schema import VALID_THEMES, AppSpec
from generator.db_design import DesignError, describe_design
from web.models import GenerationRequest, SpecDraft
from web.rate_limit import check_preparation_rate_limit
from web.spec_review import validate_reviewed_spec, validation_messages
from web.quota import allowance, fail_preparation, reserve, QuotaBusy

logger = logging.getLogger("web")
_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _build_status(record):
    if record.status == "pending":
        job = record.background_jobs.order_by("-pk").first()
        if job is not None:
            return {"queued": "Queued", "running": "Build in progress", "interrupted": "Interrupted"}.get(job.status, "Unknown status")
    return {"pending": "Build in progress", "completed": "Completed", "failed": "Build failed"}.get(record.status, "Unknown status")


@require_GET
@login_required
def history_view(request):
    drafts = Paginator(SpecDraft.objects.filter(owner=request.user).order_by("-created_at", "-pk"), 10).get_page(request.GET.get("drafts_page"))
    builds = Paginator(GenerationRequest.objects.filter(owner=request.user).order_by("-created_at", "-pk"), 10).get_page(request.GET.get("builds_page"))
    for record in builds:
        record.readable_status = _build_status(record)
    jobs = request.user.background_jobs.select_related("draft", "result").order_by("-created_at", "-pk")[:30]
    def draft_value(draft, key):
        return draft.spec.get(key) if isinstance(draft.spec, dict) else None
    def pagination(page, key, other_key, other_page):
        def link(number):
            return "?" + urlencode({key: number, other_key: other_page.number})
        return {"number": page.number, "pages": page.paginator.num_pages, "total": page.paginator.count,
                "previous": link(page.previous_page_number()) if page.has_previous() else None,
                "next": link(page.next_page_number()) if page.has_next() else None}
    payload = {
        "jobs": [{"id": j.pk, "operation": j.get_operation_display(), "status": j.get_status_display(),
                  "url": reverse('background_job', args=[j.pk]),
                  "result_url": reverse('build_result', args=[j.result_id]) if j.status == 'succeeded' and j.result_id else None} for j in jobs],
        "drafts": [{"id": d.pk, "name": draft_value(d, 'app_name') or 'Untitled specification',
                    "theme": draft_value(d, 'theme') or d.selected_theme, "status": d.get_state_display(),
                    "created": d.created_at, "updated": d.updated_at,
                    "url": reverse('draft_review', args=[d.pk]) if d.state in {'ready','failed','built'} else None} for d in drafts],
        "builds": [{"id": r.pk, "name": r.app_name or 'Unnamed application', "theme": r.theme,
                    "status": r.readable_status, "created": r.created_at, "legacy": not r.draft_id,
                    "url": reverse('build_result', args=[r.pk]),
                    "zip": reverse('download_package', args=[r.pk,'zip']) if r.status == 'completed' else None,
                    "pdf": reverse('download_package', args=[r.pk,'pdf']) if r.status == 'completed' else None} for r in builds],
        "draft_pagination": pagination(drafts, 'drafts_page', 'builds_page', builds),
        "build_pagination": pagination(builds, 'builds_page', 'drafts_page', drafts),
        "home": reverse('home')}
    response = render(request, "web/history.html", {"drafts_page": drafts, "builds_page": builds, "jobs": jobs, "react_payload": payload})
    response["Cache-Control"] = "private, no-store"
    return response


@require_GET
@login_required
def build_result_view(request, job_id):
    record = get_object_or_404(GenerationRequest, pk=job_id, owner=request.user)
    from web.windows_package import windows_artifact
    windows_state, _ = windows_artifact(record) if record.status == 'completed' else ('unavailable', None)
    usage = record.draft.usage if record.draft_id else {}
    payload = {"name": record.app_name or "Unnamed application", "theme": record.theme,
               "status": _build_status(record), "state": record.status, "created": record.created_at,
               "source": record.source, "revision": record.draft_revision if record.draft_id else None,
               "legacy": not record.draft_id, "latency": usage.get('latency'),
               "tokens": usage.get('tokens'), "token_accounting": usage.get('token_accounting'),
               "zip": reverse('download_package', args=[record.pk,'zip']) if record.status == 'completed' else None,
               "pdf": reverse('download_package', args=[record.pk,'pdf']) if record.status == 'completed' else None,
               "windows": reverse('download_package', args=[record.pk,'windows']) if windows_state == 'ready' else None,
               "windows_state": windows_state,
               "history": reverse('history'),
               "deployment_help": reverse('deployment_help') + '?' + urlencode({'build': record.pk}) if record.status == 'completed' else None}
    response = render(request, "web/build_detail.html", {"record": record, "readable_status": _build_status(record), "windows_state": windows_state, "react_payload": payload})
    response["Cache-Control"] = "private, no-store"
    return response


def _authentication_error(request):
    if not request.user.is_authenticated:
        return JsonResponse({
            "success": False,
            "error": "Your session has expired or you are not logged in. Log in to continue.",
            "error_code": "AUTHENTICATION_REQUIRED",
            "login_url": reverse("login") + "?" + urlencode({"next": reverse("home")}),
        }, status=401)


@login_required
@require_GET
def draft_comparison_view(request, draft_id):
    from web.requirements import draft_access_requirements
    from web.spec_review import describe_spec_changes

    draft = get_object_or_404(SpecDraft, pk=draft_id, owner=request.user)
    baseline = GenerationRequest.objects.filter(
        draft=draft, owner=request.user, status='completed', draft_revision__lt=draft.revision,
    ).order_by('-draft_revision', '-pk').first()
    changes = None
    if baseline and baseline.built_spec is not None:
        try:
            current = validate_reviewed_spec(draft.spec, draft_access_requirements(draft))
            previous = validate_reviewed_spec(baseline.built_spec)
            changes = describe_spec_changes(previous.model_dump(mode='json'), current.model_dump(mode='json'))
        except (ValidationError, ValueError, RecursionError):
            pass
    response = render(request, "web/draft_comparison.html", {
        "draft": draft, "baseline": baseline, "changes": changes,
    })
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_GET
def draft_preview_view(request, draft_id):
    from web.requirements import draft_access_requirements

    draft = get_object_or_404(SpecDraft, pk=draft_id, owner=request.user)
    try:
        spec = validate_reviewed_spec(draft.spec, draft_access_requirements(draft))
    except (ValidationError, ValueError, RecursionError):
        raise Http404("A valid saved design is required to preview this draft.") from None
    role = request.GET.get("role", spec.roles[0])
    if role not in spec.roles:
        raise Http404("Unknown application role.")
    visible = [
        {"entity": entity, "can_create": "c" in entity.permissions.get(role, "") and not entity.system_managed}
        for entity in spec.entities if "r" in entity.permissions.get(role, "")
    ]
    response = render(request, "web/draft_preview.html", {
        "draft": draft, "spec": spec, "role": role, "visible": visible,
    })
    response["Cache-Control"] = "private, no-store"
    return response


def _draft_review_response(request, draft, *, status=200, errors=None, editor_json=None):
    from web.requirements import blocks_build, draft_requirements, requirement_groups

    design = None
    requirements = []
    if draft.spec is not None:
        try:
            requirements = draft_requirements(draft)
            design = describe_design(draft.spec)
        except (ValidationError, ValueError, RecursionError) as exc:
            # An invalid persisted draft is never used as a diagram or build authority.
            design = None
            from generator.access_requirements import AccessRequirementError
            if isinstance(exc, AccessRequirementError):
                errors = list(errors or []) + [str(exc)]
    can_edit = draft.spec is not None and draft.state in {"ready", "built", "failed"}
    can_build = design is not None and not blocks_build(requirements) and draft.state in {"ready", "failed"} and (draft.prompt_locale == 'en' or bool(draft.interpreted_prompt and draft.interpretation_confirmed))
    groups = requirement_groups(requirements)
    saved_editor = json.dumps(draft.spec, indent=2)
    editor = editor_json if editor_json is not None else saved_editor
    payload = {"state": draft.state, "state_label": draft.get_state_display(), "revision": draft.revision,
               "prompt": draft.original_prompt, "locale": draft.prompt_locale,
               "interpreted_prompt": draft.interpreted_prompt, "interpretation_confirmed": draft.interpretation_confirmed,
               "spec": draft.spec, "editor": editor, "saved_editor": saved_editor if editor != saved_editor else None, "errors": errors or [],
               "needs_repreparation": draft.access_requirements is None,
               "design": design, "requirements": requirements, "can_edit": can_edit, "can_build": can_build,
               "requirement_groups": groups,
               "comparison_url": reverse('draft_comparison', args=[draft.pk]) if design is not None else "",
               "preview_url": reverse('draft_preview', args=[draft.pk]) if design is not None else "",
               "review_url": reverse('draft_review', args=[draft.pk]), "build_url": reverse('build_draft', args=[draft.pk]),
               "home": reverse('home'), "history": reverse('history'),
               "login": reverse('login') + '?' + urlencode({'next': reverse('draft_review', args=[draft.pk])})}
    response = render(request, "web/draft_review.html", {
        "draft": draft, "saved_spec": draft.spec, "editor_json": editor, "errors": errors or [],
        "design": design, "requirements": requirements, "can_edit": can_edit, "can_build": can_build,
               "requirement_groups": groups,
        "react_payload": payload,
    }, status=status)
    response["Cache-Control"] = "private, no-store"
    return response


@require_http_methods(["GET", "POST"])
def draft_review_view(request, draft_id):
    auth_error = _authentication_error(request)
    if auth_error is not None:
        return auth_error
    draft = get_object_or_404(SpecDraft, pk=draft_id, owner=request.user)
    if request.method == "POST":
        editor_json = request.POST.get("spec_json", "")
        if request.POST.get("revision") != str(draft.revision) or draft.state not in {"ready", "built", "failed"}:
            return _draft_review_response(request, draft, status=409, errors=[
                "The draft changed or is currently building. Reload the saved draft before editing.",
            ], editor_json=editor_json)
        if request.POST.get('action') == 'confirm_interpretation':
            if draft.prompt_locale == 'en' or draft.interpretation_confirmed or not draft.interpreted_prompt or request.POST.get('confirmed') != 'yes':
                return _draft_review_response(request, draft, status=400, errors=['Confirm the interpreted requirements before continuing.'])
            changed = SpecDraft.objects.filter(pk=draft.pk, owner=request.user, revision=draft.revision,
                state__in=['ready', 'built', 'failed'], interpreted_prompt=draft.interpreted_prompt).update(
                    interpretation_confirmed=True, state='ready', revision=F('revision') + 1, updated_at=timezone.now())
            if not changed:
                return _draft_review_response(request, draft, status=409, errors=['The draft changed. Reload before confirming.'])
            return redirect('draft_review', draft_id=draft.pk)
        if request.POST.get('action') == 'resolve_requirement':
            from web.requirements import draft_requirements, decision_allowed
            try:
                rows = draft_requirements(draft)
                row = next((item for item in rows if item['id'] == request.POST.get('requirement_id')), None)
                decision = request.POST.get('decision', '')
                if row is None or not decision_allowed(row, decision, draft.spec):
                    return _draft_review_response(request, draft, status=400, errors=['Invalid requirement decision.'])
                decisions = dict(draft.requirement_decisions)
                decisions[row['id']] = decision
                changed = SpecDraft.objects.filter(pk=draft.pk, owner=request.user, revision=draft.revision,
                    state__in=['ready', 'built', 'failed']).update(requirement_decisions=decisions,
                        state='ready', revision=F('revision') + 1, updated_at=timezone.now())
                if not changed:
                    return _draft_review_response(request, draft, status=409, errors=['The draft changed. Reload before saving.'])
                return redirect('draft_review', draft_id=draft.pk)
            except (ValidationError, ValueError, DesignError, RecursionError):
                return _draft_review_response(request, draft, status=400, errors=['The saved specification is invalid.'])
        try:
            if len(editor_json) > 1048576:
                return _draft_review_response(request, draft, status=400,
                    errors=["Specification JSON must be at most 1 MiB."], editor_json=editor_json)
            from web.requirements import draft_access_requirements
            spec = validate_reviewed_spec(json.loads(editor_json), draft_access_requirements(draft))
        except json.JSONDecodeError as exc:
            return _draft_review_response(request, draft, status=400,
                errors=[f"Invalid JSON at line {exc.lineno}, column {exc.colno}."], editor_json=editor_json)
        except ValidationError as exc:
            return _draft_review_response(request, draft, status=400,
                errors=validation_messages(exc), editor_json=editor_json)
        except DesignError as exc:
            return _draft_review_response(request, draft, status=400,
                errors=[str(exc)], editor_json=editor_json)
        except ValueError as exc:
            from generator.access_requirements import AccessRequirementError
            if isinstance(exc, AccessRequirementError):
                return _draft_review_response(request, draft, status=400, errors=[str(exc)], editor_json=editor_json)
            return _draft_review_response(request, draft, status=400,
                errors=["Specification JSON is too deeply nested or unsupported."], editor_json=editor_json)
        except RecursionError:
            return _draft_review_response(request, draft, status=400,
                errors=["Specification JSON is too deeply nested or unsupported."], editor_json=editor_json)
        try:
            changed = SpecDraft.objects.filter(pk=draft.pk, owner=request.user, revision=draft.revision,
                state__in=["ready", "built", "failed"]).update(
                    spec=spec.model_dump(mode="json"), state="ready", revision=F("revision") + 1,
                    error_message="", updated_at=timezone.now())
        except Exception:
            logger.error("DRAFT_SAVE_FAILED")
            return _draft_review_response(request, draft, status=500,
                errors=["The specification could not be saved. Please try again."], editor_json=editor_json)
        if not changed:
            draft.refresh_from_db()
            return _draft_review_response(request, draft, status=409,
                errors=["The draft changed. Reload before saving."], editor_json=editor_json)
        return redirect("draft_review", draft_id=draft.pk)
    return _draft_review_response(request, draft)


def _usage_payload(info):
    if info.get("source") in {"blueprint", "cache"}:
        tokens, status = 0, "complete"
    else:
        tokens = info.get("total_tokens")
        if tokens is None:
            tokens = info.get("tokens")
        reported = type(tokens) is int and tokens >= 0
        if reported and info.get("usage_complete") is True:
            status = "complete"
        elif reported and tokens > 0:
            status = "partial"
        else:
            tokens, status = None, "unknown"
    return {"tokens": tokens, "token_accounting": status, "usage_complete": status == "complete"}


def _load_themes_data() -> dict[str, dict[str, str]]:
    """Load theme definitions from themes/themes.json."""
    themes_file = _ROOT / "themes" / "themes.json"
    if themes_file.is_file():
        try:
            return json.loads(themes_file.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "midnight": {"bg": "#0f1117", "accent": "#6c8cff"},
        "light-clean": {"bg": "#f6f7f9", "accent": "#2563eb"},
        "brutalist": {"bg": "#f4f1ea", "accent": "#ff5a1f"},
        "ocean": {"bg": "#0b1f2e", "accent": "#1fb6d4"},
        "forest": {"bg": "#101a14", "accent": "#4caf6a"},
    }


SAMPLE_PROMPTS = [
    {"title": "Library", "prompt": "Manage a library catalog with books, authors, members and loans. Librarians manage records and members can view the catalog.", "theme": "midnight", "workflow": "Track a book, its author and the member associated with a loan."},
    {"title": "Inventory", "prompt": "Manage inventory with products, suppliers, warehouses and stock records. Staff manage inventory and managers review records.", "theme": "forest", "workflow": "Organize products and suppliers, then review stock records by warehouse."},
    {"title": "Leave Approval", "prompt": "Manage leave requests with employees and managers. Employees submit requests with start and end dates; managers approve or reject submitted requests, with a rejection reason.", "theme": "ocean", "workflow": "Review a request, then use the supported submit, approve or reject workflow."},
]


@login_required
def generator_home(request: HttpRequest) -> HttpResponse:
    """Render the AppForge main generator UI."""
    is_allowed, remaining, limit = check_preparation_rate_limit(request)
    themes = _load_themes_data()

    context = {
        "themes": themes,
        "valid_themes": sorted(VALID_THEMES),
        "rate_limit_remaining": remaining,
        "rate_limit_total": limit,
        "is_rate_limited": not is_allowed,
        "sample_prompts": SAMPLE_PROMPTS,
        "preparation_key": uuid.uuid4().hex,
        "first_run": not SpecDraft.objects.filter(owner=request.user).exists() and not GenerationRequest.objects.filter(owner=request.user).exists(),
        "speech_adapter": getattr(settings, "APPFORGE_SPEECH_ADAPTER", "browser"),
    }
    if request.user.is_authenticated:
        context["account_remaining"], context["account_limit"] = allowance(request.user)
    return render(request, "web/index.html", context)


@require_GET
def theme_preview_api(request: HttpRequest, theme_name: str) -> JsonResponse:
    """Return styling tokens for a given theme."""
    themes = _load_themes_data()
    theme_info = themes.get(theme_name)
    if not theme_info:
        return JsonResponse({"error": f"Unknown theme '{theme_name}'"}, status=404)
    return JsonResponse({"theme": theme_name, "tokens": theme_info})


def _limit_error(limit):
    return JsonResponse({"success": False, "error": f"Daily limit reached. The IP limit is {limit} attempts per work stage in 24 hours.",
                         "error_code": "IP_LIMIT_REACHED", "remaining": 0}, status=429)


def _account_limit_error():
    return JsonResponse({"success": False, "error": "Daily account allowance reached.",
                         "error_code": "ACCOUNT_LIMIT_REACHED", "account_remaining": 0}, status=429)


def _quota_busy():
    return JsonResponse({"success": False, "error": "The account allowance is temporarily busy. Please try again.",
                         "error_code": "QUOTA_BUSY"}, status=503)


@require_POST
def generate_app_view(request: HttpRequest) -> JsonResponse:
    """Compatibility entry point for the enqueue-only preparation endpoint."""
    from web.job_views import prepare
    return prepare(request)


@require_POST
def build_draft_view(request, draft_id):
    """Compatibility entry point for the enqueue-only build endpoint."""
    from web.job_views import build
    return build(request, draft_id)


def _draft_conflict():
    return JsonResponse({"success": False, "error_code": "DRAFT_CONFLICT",
        "error": "This draft changed, is building, or has already been built. Reload the saved review before submitting."}, status=409)


@require_GET
@login_required
def download_package_view(request: HttpRequest, job_id: int, file_type: str) -> HttpResponse:
    """Serve generated ZIP or PDF artifact."""
    from web.artifacts import artifact_path, still_same_file

    if file_type not in {"zip", "pdf", "windows"}:
        raise Http404("Artifact type not found")
    try:
        gen_rec = GenerationRequest.objects.get(id=job_id, status="completed", owner=request.user)
    except GenerationRequest.DoesNotExist:
        raise Http404("Generation job not found")

    if file_type == 'windows':
        from web.windows_package import windows_artifact
        _, target_path = windows_artifact(gen_rec)
        if target_path is None:
            return JsonResponse({"error": "This Windows application is unavailable or has expired.",
                                 "error_code": "ARTIFACT_MISSING"}, status=410)
    else:
        target_path = artifact_path(gen_rec, file_type)
    if target_path is None or not target_path.is_file():
        return JsonResponse({"error": "This download has expired or is no longer available.",
                             "error_code": "ARTIFACT_MISSING"}, status=410)

    content_type = "application/zip" if file_type in {"zip", "windows"} else "application/pdf"
    try:
        stream = open(target_path, "rb")
        try:
            if not still_same_file(target_path, stream):
                raise OSError("Artifact changed before delivery")
            response = FileResponse(stream, content_type=content_type, as_attachment=True, filename=target_path.name)
        except Exception:
            stream.close()
            raise
    except OSError:
        logger.error("ARTIFACT_UNAVAILABLE")
        return JsonResponse({"error": "The artifact is unavailable. Please try again.",
                             "error_code": "ARTIFACT_UNAVAILABLE"}, status=500)
    response["Cache-Control"] = "private, no-store"
    return response


def sql_terminal_view(request: HttpRequest) -> HttpResponse:
    """Preserved Terminal.SQL assistant at /sql/."""
    return render(request, "web/sql_terminal.html", {
        "title": "Terminal.SQL Assistant",
    })
