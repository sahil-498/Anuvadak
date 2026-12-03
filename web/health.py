"""Public probes report no configuration, paths, or exception details."""
from datetime import timedelta
from pathlib import Path
import os

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET
from web.models import BackgroundJob, WorkerHeartbeat


@require_GET
def live(request):
    return JsonResponse({'status': 'ok'})


def readiness():
    try:
        BackgroundJob.objects.exists()
        fresh = WorkerHeartbeat.objects.filter(seen_at__gte=timezone.now() - timedelta(seconds=90)).exists()
        root = Path(settings.MEDIA_ROOT)
        resources = root.is_dir() and os.access(root, os.W_OK)
    except Exception:
        return {'status': 'unavailable', 'worker': 'unknown'}
    return {'status': 'ready' if resources and fresh else 'unavailable',
            'worker': 'fresh' if fresh else 'stale'}


@require_GET
def ready(request):
    status = readiness()
    return JsonResponse(status, status=200 if status['status'] == 'ready' else 503)


@login_required
@require_GET
def build_readiness(request):
    configured = any(os.environ.get(name, '').strip() for name in (
        'GROQ_API_KEY', 'GROQ_API_KEY_1', 'GROQ_API_KEY_2', 'GROQ_API_KEY_3', 'GEMINI_API_KEY',
    ))
    response = render(request, 'web/build_readiness.html', {
        'readiness': readiness(), 'provider_configured': configured,
    })
    response['Cache-Control'] = 'private, no-store'
    return response
