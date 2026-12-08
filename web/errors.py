"""Fail-closed, content-negotiated error views for the Anuvadak portal."""
from __future__ import annotations

from django.http import JsonResponse
from django.shortcuts import render

_JSON_PATH_PREFIXES = ('/api/', '/generate/', '/sql/query/')


def _wants_json(request) -> bool:
    if request is None:
        return False
    path = getattr(request, 'path', '') or ''
    if path.startswith(_JSON_PATH_PREFIXES) or (path.startswith('/drafts/') and path.endswith('/build/')):
        return True
    accept = (request.headers.get('Accept', '') if hasattr(request, 'headers') else '') or ''
    if 'application/json' in accept and 'text/html' not in accept:
        return True
    return False


def bad_request(request, exception=None):
    if _wants_json(request):
        return JsonResponse({'success': False, 'error_code': 'BAD_REQUEST', 'error': 'Bad request.'}, status=400)
    return render(request, '400.html', status=400)


def permission_denied(request, exception=None):
    if _wants_json(request):
        return JsonResponse({'success': False, 'error_code': 'PERMISSION_DENIED', 'error': 'Permission denied.'}, status=403)
    return render(request, '403.html', status=403)


def csrf_failure(request, reason=''):
    if _wants_json(request):
        return JsonResponse({'success': False, 'error_code': 'CSRF_FAILED', 'error': 'Security verification failed. Reload and retry.'}, status=403)
    return render(request, '403_csrf.html', status=403)


def page_not_found(request, exception=None):
    if _wants_json(request):
        return JsonResponse({'success': False, 'error_code': 'NOT_FOUND', 'error': 'Not found.'}, status=404)
    return render(request, '404.html', status=404)


def server_error(request):
    if _wants_json(request):
        return JsonResponse({'success': False, 'error_code': 'SERVER_ERROR', 'error': 'An unexpected server error occurred.'}, status=500)
    return render(request, '500.html', status=500)


def rate_limited_response(request, message='Too many attempts. Please try again later.'):
    if _wants_json(request):
        return JsonResponse({'success': False, 'error_code': 'RATE_LIMITED', 'error': message}, status=429)
    return render(request, '429.html', {'rate_limit_message': message}, status=429)
