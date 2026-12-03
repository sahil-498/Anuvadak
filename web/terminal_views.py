import hashlib
import json
import secrets
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db import DatabaseError
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from web.models import TerminalPending
from web import terminal_admission, terminal_sql


def clear(request):
    if request.session.session_key:
        TerminalPending.objects.filter(user=request.user, session_key=request.session.session_key).delete()


@require_GET
@login_required
def terminal_page(request):
    return render(request, "web/sql_terminal.html")


@require_POST
def terminal_action(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Log in to use the terminal."}, status=401)
    attempt = None
    try:
        data = json.loads(request.body)
        action = data.get("action")
        if action == "cancel":
            clear(request)
            return JsonResponse({"message": "Pending query cancelled."})
        if not request.user.has_perm("web.can_query_terminal"):
            clear(request)
            return JsonResponse({"error": "Permission denied."}, status=403)
        if action == "confirm":
            token = data.get("token", "")
            if not isinstance(token, str) or len(token) > 128 or not request.session.session_key:
                clear(request)
                return JsonResponse({"error": "Confirmation is unavailable."}, status=400)
            digest = hashlib.sha256(token.encode()).hexdigest()
            pending = TerminalPending.objects.filter(user=request.user, session_key=request.session.session_key, token_hash=digest, claimed=False, expires_at__gt=timezone.now()).first()
            if pending is None:
                clear(request)
                return JsonResponse({"error": "Confirmation expired or already used."}, status=400)
            if not request.user.has_perm("web.can_modify_terminal"):
                clear(request)
                return JsonResponse({"error": "Permission denied."}, status=403)
            if not TerminalPending.objects.filter(pk=pending.pk, claimed=False, expires_at__gt=timezone.now()).update(claimed=True):
                return JsonResponse({"error": "Confirmation expired or already used."}, status=409)
            try:
                operation, result = terminal_sql.execute(pending.sql)
                if operation not in {"INSERT", "UPDATE", "DELETE"}:
                    raise ValueError("Invalid confirmation")
                return JsonResponse({"message": "Modification completed.", "result": result})
            finally:
                clear(request)
        if action != "query" or not isinstance(data.get("query"), str) or not data["query"].strip() or len(data["query"]) > 8000:
            clear(request)
            return JsonResponse({"error": "Enter a valid query."}, status=400)
        try:
            attempt = terminal_admission.reserve(request.user)
        except terminal_admission.TerminalLimited as exc:
            return JsonResponse({"error": str(exc)}, status=429)
        except DatabaseError:
            return JsonResponse({"error": "Terminal.SQL admission is temporarily unavailable."}, status=503)
        clear(request)
        sql = terminal_sql.translate(data["query"].strip())
        operation, _ = terminal_sql.execute(sql, validate_only=True)
        if operation == "SELECT":
            _, result = terminal_sql.execute(sql)
            return JsonResponse({"sql": sql, "result": result})
        if not request.user.has_perm("web.can_modify_terminal"):
            return JsonResponse({"error": "Permission denied."}, status=403)
        if not request.session.session_key:
            request.session.create()
        token = secrets.token_urlsafe(32)
        TerminalPending.objects.create(user=request.user, session_key=request.session.session_key,
            token_hash=hashlib.sha256(token.encode()).hexdigest(), sql=sql, expires_at=timezone.now() + timedelta(minutes=5))
        return JsonResponse({"sql": sql, "confirmation_required": True, "token": token})
    except Exception:
        try:
            clear(request)
        except Exception:
            pass
        return JsonResponse({"error": "The query could not be completed. Check the supported SQL and try again."}, status=400)
    finally:
        if attempt is not None:
            terminal_admission.release(attempt)
