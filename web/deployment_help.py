"""Owner-scoped deployment help requests; no notification is sent here."""
import re
import uuid

from django import forms
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, OperationalError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from web.models import DeploymentHelpRequest, GenerationRequest


_SECRET = re.compile(
    r'(?i)(?:-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:password|passwd|pwd|api[_ -]?key|secret|access[_ -]?token|database[_ -]?url)\s*(?:[:=]|\bis\b)\s*\S+|\b[a-z][a-z0-9_]*(?:password|passwd|secret|token|api_key|access_key)\s*[:=]\s*\S+|\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?)://\S+|\bhttps?://[^\s/@:]+:[^\s/@]+@|\bbearer\s+[a-z0-9._~+/-]{12,}|\b(?:sk-[a-z0-9_-]{16,}|ghp_[a-z0-9]{20,}|AKIA[A-Z0-9]{16}))'
)


class DeploymentHelpForm(forms.Form):
    build = forms.ModelChoiceField(queryset=GenerationRequest.objects.none())
    reply_email = forms.EmailField(max_length=254)
    issue = forms.CharField(max_length=4000, strip=True, widget=forms.Textarea)
    platform = forms.CharField(max_length=80, strip=True, required=False)
    request_key = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, *args, owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['build'].queryset = GenerationRequest.objects.filter(owner=owner, status='completed').order_by('-created_at', '-pk')

    def clean(self):
        cleaned = super().clean()
        for field in ('issue', 'platform'):
            if _SECRET.search(self.data.get(field, '')):
                self.add_error(field, 'Remove credentials or connection strings before submitting.')
        return cleaned


def _render_form(request, form, status=200):
    builds = form.fields['build'].queryset
    values = {name: form[name].value() or '' for name in ('build', 'reply_email', 'issue', 'platform', 'request_key')}
    for name in ('issue', 'platform'):
        if _SECRET.search(str(values[name])):
            values[name] = ''
    payload = {'screen': 'form', 'builds': [{'id': b.pk, 'name': b.app_name or 'Unnamed application', 'created': b.created_at} for b in builds],
               'values': values, 'errors': {name: list(errors) for name, errors in form.errors.items()},
               'action': reverse('deployment_help'), 'home': reverse('home'), 'history': reverse('history')}
    response = render(request, 'web/deployment_help.html', {'form': form, 'payload': payload}, status=status)
    response['Cache-Control'] = 'private, no-store'
    return response


@login_required
@require_http_methods(['GET', 'POST'])
def request_help(request):
    if request.method == 'GET':
        initial = {'request_key': uuid.uuid4(), 'reply_email': request.user.email, 'build': request.GET.get('build', '')}
        return _render_form(request, DeploymentHelpForm(owner=request.user, initial=initial))
    form = DeploymentHelpForm(request.POST, owner=request.user)
    if not form.is_valid():
        # Never reflect recognizable credentials into either React or the HTML fallback.
        data = form.data.copy()
        for name in ('issue', 'platform'):
            if _SECRET.search(data.get(name, '')):
                data[name] = ''
        form.data = data
        return _render_form(request, form, status=400)
    data = form.cleaned_data
    try:
        with transaction.atomic():
            build = GenerationRequest.objects.select_for_update().get(pk=data['build'].pk, owner=request.user, status='completed')
            item, created = DeploymentHelpRequest.objects.get_or_create(
                owner=request.user, request_key=data['request_key'],
                defaults={'build': build, 'reply_email': data['reply_email'], 'issue': data['issue'], 'platform': data['platform']})
    except GenerationRequest.DoesNotExist:
        form.add_error('build', 'Select one of your completed builds.')
        return _render_form(request, form, status=400)
    except OperationalError:
        form.add_error(None, 'The request could not be saved right now. Please try again.')
        return _render_form(request, form, status=503)
    except IntegrityError:
        item = DeploymentHelpRequest.objects.get(owner=request.user, request_key=data['request_key'])
        created = False
    if not created and (item.build_id != data['build'].pk or item.reply_email != data['reply_email']
                        or item.issue != data['issue'] or item.platform != data['platform']):
        form.add_error(None, 'This submission key was already used. Reload the page to start a new request.')
        return _render_form(request, form, status=409)
    return redirect('deployment_help_detail', reference=item.pk)


@login_required
@require_GET
def request_detail(request, reference):
    item = get_object_or_404(DeploymentHelpRequest, pk=reference, owner=request.user)
    payload = {'screen': 'detail', 'reference': str(item.pk), 'status': item.get_status_display(),
               'build_name': item.build.app_name or 'Unnamed application', 'history': reverse('history'), 'new': reverse('deployment_help')}
    response = render(request, 'web/deployment_help.html', {'item': item, 'payload': payload})
    response['Cache-Control'] = 'private, no-store'
    return response
