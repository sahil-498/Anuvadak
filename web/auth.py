"""Portal accounts, separate from authentication in generated projects."""

from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth import get_user_model
from django import forms
from datetime import timedelta
import hashlib
import logging
import secrets
import uuid

from django.conf import settings
from django.contrib.auth.views import LoginView, RedirectURLMixin
from django.db import IntegrityError, OperationalError, connection, transaction
from django.db.models import F
from django.http import Http404, HttpResponse
from django.forms.utils import ErrorList
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.shortcuts import redirect, render
from django.views.generic.edit import FormView
from django.views import View
from templates_src.config.hosted_auth.throttle import limit_login
from web.errors import rate_limited_response
from web.models import AuthenticationWindow, EmailSignupChallenge
from web.rate_limit import get_client_ip
from web.transactional_email import create_message

logger = logging.getLogger(__name__)
SIGNUP_CODE_EXPIRY_MINUTES = 10


class AuthenticationThrottle:
    """Limit POSTs per direct peer and endpoint, across local SQLite workers."""
    def post(self, request, *args, **kwargs):
        address = get_client_ip(request)
        key = hashlib.sha256((self.throttle_action + ':' + address).encode()).hexdigest()
        now = timezone.now()
        cutoff = now - timedelta(seconds=max(1, getattr(settings, 'APPFORGE_AUTH_WINDOW_SECONDS', 300)))
        limit = max(0, getattr(settings, 'APPFORGE_AUTH_ATTEMPTS', 10))
        if not limit:
            return rate_limited_response(request)
        table = connection.ops.quote_name(AuthenticationWindow._meta.db_table)
        try:
            with connection.cursor() as cursor:
                cursor.execute(f"INSERT INTO {table} (key, started_at, attempts) VALUES (%s, %s, 1) "
                               f"ON CONFLICT(key) DO UPDATE SET "
                               f"started_at=CASE WHEN {table}.started_at <= %s THEN %s ELSE {table}.started_at END, "
                               f"attempts=CASE WHEN {table}.started_at <= %s THEN 1 ELSE {table}.attempts+1 END "
                               f"WHERE {table}.started_at <= %s OR {table}.attempts < %s",
                               [key, now, cutoff, now, cutoff, cutoff, limit])
                accepted = cursor.rowcount == 1
            # Limit per-request housekeeping and recheck age when deleting so
            # an active window cannot be removed after a concurrent refresh.
            expired = list(AuthenticationWindow.objects.filter(started_at__lte=cutoff)
                           .exclude(key=key).exclude(key__startswith='e:').values_list('key', flat=True)[:100])
            if expired:
                AuthenticationWindow.objects.filter(key__in=expired, started_at__lte=cutoff).delete()
        except OperationalError:
            return HttpResponse('Authentication is temporarily busy. Please try again.', status=503)
        if not accepted:
            return rate_limited_response(request)
        return super().post(request, *args, **kwargs)


class PortalEmailBackend(ModelBackend):
    """Keep username login and allow an unambiguous email to identify the user."""
    def authenticate(self, request, username=None, password=None, **kwargs):
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is not None or not username or not password or '@' not in username:
            return user
        if get_user_model().objects.filter(**{get_user_model().USERNAME_FIELD: username}).exists():
            return None
        candidates = list(get_user_model().objects.filter(email__iexact=username.strip())[:2])
        if len(candidates) == 1 and candidates[0].check_password(password) and self.user_can_authenticate(candidates[0]):
            return candidates[0]
        return None


class PortalAuthenticationForm(AuthenticationForm):
    username = forms.CharField(label='Username or email', max_length=254, widget=forms.TextInput(attrs={'autofocus': True, 'autocomplete': 'username'}))


class ThrottledLoginView(LoginView):
    authentication_form = PortalAuthenticationForm

    def post(self, request, *args, **kwargs):
        blocked = limit_login(request, AuthenticationWindow, accepts_email=True)
        if blocked is not None:
            if blocked.status_code == 429:
                return rate_limited_response(request)
            return blocked
        return super().post(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs, google_enabled=settings.GOOGLE_SIGNIN_ENABLED)


def password_reset(request):
    if not getattr(settings, "APPFORGE_PASSWORD_RESET_ENABLED", True):
        raise Http404
    from allauth.account.views import password_reset as allauth_password_reset
    return allauth_password_reset(request)


class SignupForm(UserCreationForm):
    email = forms.EmailField(max_length=254, required=True)

    class Meta(UserCreationForm.Meta):
        fields = ('username', 'email')


def _code_digest(challenge_id, code):
    return salted_hmac('web.signup.code', f'{challenge_id}:{code}', algorithm='sha256').hexdigest()


def _deliver_code(challenge, code):
    if not settings.DEFAULT_FROM_EMAIL:
        return False
    now = timezone.now()
    key = 'e:' + hashlib.sha256(('signup-email:' + challenge.email).encode()).hexdigest()[:62]
    cutoff = now - timedelta(hours=1)
    table = connection.ops.quote_name(AuthenticationWindow._meta.db_table)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"INSERT INTO {table} (key, started_at, attempts) VALUES (%s, %s, 1) "
                           f"ON CONFLICT(key) DO UPDATE SET "
                           f"started_at=CASE WHEN {table}.started_at <= %s THEN %s ELSE {table}.started_at END, "
                           f"attempts=CASE WHEN {table}.started_at <= %s THEN 1 ELSE {table}.attempts+1 END "
                           f"WHERE {table}.started_at <= %s OR {table}.attempts < %s",
                           [key, now, cutoff, now, cutoff, cutoff, 5])
            if cursor.rowcount != 1:
                return True
        stale = list(AuthenticationWindow.objects.filter(key__startswith='e:', started_at__lte=cutoff)
                     .exclude(key=key).values_list('key', flat=True)[:100])
        if stale:
            AuthenticationWindow.objects.filter(key__in=stale, started_at__lte=cutoff).delete()
        return create_message('verification', challenge.email, code=code,
                              expiry_minutes=SIGNUP_CODE_EXPIRY_MINUTES, decoy=challenge.decoy).send() == 1
    except Exception:
        # Do not disclose addresses, codes, or backend exception details.
        return False


_DELIVERY_ERROR = ('We could not confirm email delivery. If a code arrives, use it; '
                   'otherwise wait a minute and try Resend code.')


def _send_confirmation(recipient):
    try:
        if create_message('confirmation', recipient).send() != 1:
            logger.warning('Account confirmation email delivery failed.')
    except Exception:
        logger.warning('Account confirmation email delivery failed.')


class SignupView(AuthenticationThrottle, RedirectURLMixin, FormView):
    throttle_action = 'signup'
    template_name = "web/signup.html"
    form_class = SignupForm
    next_page = "home"

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs, next=self.get_redirect_url(), google_enabled=settings.GOOGLE_SIGNIN_ENABLED)

    def form_valid(self, form):
        if not settings.DEFAULT_FROM_EMAIL:
            form.add_error(None, 'Email verification is temporarily unavailable. Please try again later.')
            return self.form_invalid(form)
        email = form.cleaned_data['email'].strip().lower()
        from allauth.account.models import EmailAddress
        decoy = (get_user_model().objects.filter(email__iexact=email).exists()
                 or EmailAddress.objects.filter(email__iexact=email, verified=True).exists())
        user = form.save(commit=False)
        user.set_password(form.cleaned_data['password1'])
        code = f'{secrets.randbelow(1000000):06d}'
        now = timezone.now()
        challenge = EmailSignupChallenge(username=user.username, email=email, password_hash='' if decoy else user.password,
                                         expires_at=now + timedelta(minutes=SIGNUP_CODE_EXPIRY_MINUTES), last_sent_at=now, decoy=decoy)
        challenge.code_digest = _code_digest(challenge.id, code)
        challenge.save()
        self.request.session['signup_challenge'] = str(challenge.pk)
        self.request.session['signup_next'] = self.get_redirect_url() or '/workbench/'
        if not _deliver_code(challenge, code):
            form.add_error(None, _DELIVERY_ERROR)
            return self.form_invalid(form)
        return redirect('signup_verify')

    def form_invalid(self, form):
        if form.has_error('username', 'unique'):
            form.errors['username'] = ErrorList(['Unable to create an account with these details.'])
        return super().form_invalid(form)


def _challenge_id(request):
    try:
        return uuid.UUID(request.session.get('signup_challenge', ''))
    except (ValueError, TypeError, AttributeError):
        return None


class _VerifySignupView(View):
    template_name = 'web/verify_email.html'

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name)

    def post(self, request, *args, **kwargs):
        from allauth.account.models import EmailAddress
        pk = _challenge_id(request)
        code = request.POST.get('code', '').strip()
        try:
            with transaction.atomic():
                eligible = EmailSignupChallenge.objects.filter(pk=pk, consumed=False, attempts__lt=5, expires_at__gt=timezone.now())
                if eligible.update(attempts=F('attempts') + 1):
                    challenge = EmailSignupChallenge.objects.get(pk=pk)
                    if (not challenge.decoy and len(code) == 6 and code.isascii() and code.isdigit()
                            and constant_time_compare(challenge.code_digest, _code_digest(pk, code))
                            and not get_user_model().objects.filter(email__iexact=challenge.email).exists()
                            and not EmailAddress.objects.filter(email__iexact=challenge.email, verified=True).exists()):
                        changed = EmailSignupChallenge.objects.filter(pk=pk, consumed=False).update(consumed=True, code_digest='', password_hash='')
                        if changed:
                            user = get_user_model().objects.create(username=challenge.username, email=challenge.email, password=challenge.password_hash)
                            EmailAddress.objects.create(user=user, email=challenge.email, verified=True, primary=True)
                            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
                            destination = request.session.pop('signup_next', '/workbench/')
                            request.session.pop('signup_challenge', None)
                            transaction.on_commit(lambda: _send_confirmation(challenge.email))
                            return redirect(destination)
        except IntegrityError:
            pass
        return render(request, self.template_name, {'error': 'The code is invalid, expired, or unavailable.'})


class VerifySignupView(AuthenticationThrottle, _VerifySignupView):
    throttle_action = 'signup_verify'


class _ResendSignupView(View):
    def post(self, request, *args, **kwargs):
        pk = _challenge_id(request)
        now = timezone.now()
        code = f'{secrets.randbelow(1000000):06d}'
        if pk and EmailSignupChallenge.objects.filter(pk=pk, consumed=False, attempts__lt=5, send_count__lt=5,
                last_sent_at__lte=now - timedelta(seconds=60)).update(
                    code_digest=_code_digest(pk, code), expires_at=now + timedelta(minutes=SIGNUP_CODE_EXPIRY_MINUTES),
                    last_sent_at=now, send_count=F('send_count') + 1):
            if not _deliver_code(EmailSignupChallenge.objects.get(pk=pk), code):
                return render(request, 'web/verify_email.html', {'error': _DELIVERY_ERROR})
        return redirect('signup_verify')


class ResendSignupView(AuthenticationThrottle, _ResendSignupView):
    throttle_action = 'signup_resend'


@login_required
def google_link(request):
    from allauth.socialaccount.models import SocialAccount

    return render(request, 'web/link_google.html', {
        'google_enabled': settings.GOOGLE_SIGNIN_ENABLED,
        'google_connected': SocialAccount.objects.filter(user=request.user, provider='google').exists(),
    })


@login_required
def google_connections(request):
    from allauth.socialaccount.adapter import get_adapter
    from allauth.socialaccount.models import SocialAccount, SocialApp
    from allauth.socialaccount.views import connections
    from django.core.exceptions import MultipleObjectsReturned

    if SocialAccount.objects.filter(user=request.user, provider='google').exists():
        try:
            get_adapter().get_app(request, 'google')
        except (SocialApp.DoesNotExist, MultipleObjectsReturned):
            return render(request, 'socialaccount/connections.html', {
                'connections_unavailable': True,
            }, status=503)
    return connections(request)
