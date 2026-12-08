"""Branded portal email rendering; no external URLs are inferred from requests."""
from email.message import MIMEPart
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.core.validators import URLValidator
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string

LOGO_PATH = Path(__file__).resolve().parent / 'static' / 'web' / 'images' / 'anuvadak-wordmark-email.png'


def login_url():
    value = getattr(settings, 'APPFORGE_PUBLIC_URL', '').strip().rstrip('/')
    try:
        parsed = urlsplit(value)
        URLValidator(schemes=['http', 'https'])(value)
        if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
            return ''
    except (ValidationError, ValueError):
        return ''
    return value + '/accounts/login/'


def create_message(kind, recipient, *, code='', expiry_minutes=10, decoy=False):
    context = {'kind': 'decoy' if decoy else kind, 'code': code, 'expiry_minutes': expiry_minutes,
               'login_url': login_url() if kind == 'confirmation' else ''}
    if decoy:
        subject = 'Anuvadak account request'
        text = 'A signup was requested for this address. Sign in to your existing account if it was you.'
    else:
        subject = 'Verify your Anuvadak email' if kind == 'verification' else 'Your Anuvadak account is confirmed'
        text = render_to_string(f'web/email/{kind}.txt', context).strip()
    message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [recipient])
    # Brevo's transactional API does not expose a documented CID attachment field.
    inline = settings.MAILERS['default']['BACKEND'] != 'web.email_backends.BrevoEmailBackend'
    context['inline_logo'] = inline
    message.attach_alternative(render_to_string('web/email/transactional.html', context), 'text/html')
    if inline:
        part = MIMEPart()
        part.set_content(LOGO_PATH.read_bytes(), maintype='image', subtype='png',
                         disposition='inline', cid='<anuvadak-logo>')
        message.attach(part)
    return message
