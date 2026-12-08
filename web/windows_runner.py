"""Private pull API for the Windows packaging host."""
from datetime import timedelta
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import zipfile

from django.db import transaction
from django.db.models import F
from django.http import FileResponse, HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from generator.offline_package import _validate_archive
from web.artifacts import artifact_path
from web.models import WindowsBuild

MAX_PACKAGE_BYTES = 192 * 1024 * 1024
MAX_ATTEMPTS = 3


def configured_digest():
    return os.environ.get('APPFORGE_WINDOWS_RUNNER_SHA256', '')


def authorized(request):
    digest = configured_digest()
    value = request.headers.get('Authorization', '')
    return (len(digest) == 64 and value.startswith('Bearer ') and len(value) <= 160
            and hmac.compare_digest(hashlib.sha256(value[7:].encode()).hexdigest(), digest))


def enqueue(result_id, source):
    if configured_digest() and sys.platform != 'win32' and Path(source).is_file():
        WindowsBuild.objects.get_or_create(result_id=result_id)


@csrf_exempt
@require_POST
def claim(request):
    if not authorized(request):
        return HttpResponse(status=403)
    now = timezone.now()
    expired = WindowsBuild.objects.filter(state='building', lease_until__lte=now)
    expired.filter(attempts__gte=MAX_ATTEMPTS).update(state='failed', claim='', lease_until=None)
    expired.filter(attempts__lt=MAX_ATTEMPTS).update(state='queued', claim='', lease_until=None)
    for job in WindowsBuild.objects.filter(state='queued').select_related('result').order_by('pk')[:20]:
        path = artifact_path(job.result, 'zip')
        if path is None or not path.is_file():
            WindowsBuild.objects.filter(pk=job.pk, state='queued').update(state='failed')
            continue
        token = secrets.token_hex(32)
        claimed = WindowsBuild.objects.filter(pk=job.pk, state='queued').update(
            state='building', claim=token, attempts=F('attempts') + 1, lease_until=now + timedelta(minutes=20))
        if claimed:
            return JsonResponse({'id': job.pk, 'claim': token, 'app': job.result.app_name})
    return HttpResponse(status=204)


def active_claim(request):
    return WindowsBuild.objects.filter(state='building', lease_until__gt=timezone.now(),
                                       claim=request.headers.get('X-Build-Claim', '')[:64])


@require_GET
def source(request, pk):
    if not authorized(request):
        return HttpResponse(status=403)
    job = active_claim(request).select_related('result').filter(pk=pk).first()
    path = artifact_path(job.result, 'zip') if job else None
    try:
        return FileResponse(path.open('rb'), content_type='application/zip') if path else HttpResponse(status=404)
    except FileNotFoundError:
        return HttpResponse(status=404)


@csrf_exempt
@require_POST
def finish(request, pk):
    if not authorized(request):
        return HttpResponse(status=403)
    jobs = active_claim(request).filter(pk=pk)
    job = jobs.select_related('result').first()
    if job is None:
        return HttpResponse(status=409)
    if request.headers.get('X-Build-Failed') == '1':
        state = 'failed' if job.attempts >= MAX_ATTEMPTS else 'queued'
        return HttpResponse(status=204 if jobs.update(state=state, claim='', lease_until=None) else 409)
    try:
        size = int(request.headers.get('Content-Length', '0'))
    except ValueError:
        return HttpResponse(status=400)
    if not 0 < size <= MAX_PACKAGE_BYTES:
        return HttpResponse(status=413)
    path = artifact_path(job.result, 'zip')
    if path is None or not path.is_file():
        return HttpResponse(status=404)
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.windows-', delete=False) as upload:
            candidate = Path(upload.name)
            remaining = size
            while remaining:
                data = request.read(min(1024 * 1024, remaining))
                if not data:
                    return HttpResponse(status=400)
                upload.write(data)
                remaining -= len(data)
        app = job.result.app_name
        with zipfile.ZipFile(path) as original:
            identity = json.loads(original.read(f'{app}/appforge-offline.json'))
        if identity.get('display_name') != app:
            return HttpResponse(status=422)
        with zipfile.ZipFile(candidate) as archive:
            if sum(member.file_size for member in archive.infolist()) > 4 * MAX_PACKAGE_BYTES:
                return HttpResponse(status=413)
        _validate_archive(candidate, identity)
        with transaction.atomic():
            if not jobs.update(state='ready', claim='', lease_until=None):
                return HttpResponse(status=409)
            os.replace(candidate, path.parent / f'{app}-Windows-x64.zip')
        return HttpResponse(status=204)
    except (KeyError, OSError, RuntimeError, ValueError, zipfile.BadZipFile):
        return HttpResponse(status=422)
    finally:
        if 'candidate' in locals():
            candidate.unlink(missing_ok=True)
