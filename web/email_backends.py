"""Transactional email delivery for the portal."""
import base64
import json
from email.message import MIMEPart
from email.utils import parseaddr
from pathlib import Path

import requests
from django.core.mail.backends.base import BaseEmailBackend


class EmailDeliveryError(Exception):
    """A delivery failed without exposing provider details."""


class GmailEmailBackend(BaseEmailBackend):
    """Use a locally authorized Gmail account without retrying message sends."""

    def __init__(self, credentials_file='', timeout=10, fail_silently=False, **kwargs):
        super().__init__(**kwargs)
        self.credentials_file = credentials_file
        self.timeout = timeout
        self.fail_silently = fail_silently

    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages or ():
            try:
                path = Path(self.credentials_file)
                if not path.is_absolute() or not path.is_file():
                    raise EmailDeliveryError('Email delivery is unavailable')
                with path.open(encoding='utf-8') as handle:
                    credential = json.load(handle)
                sender = parseaddr(message.from_email)[1].lower()
                if (sender != 'anuvadak01@gmail.com' or credential.get('account', '').lower() != sender
                        or credential.get('token_uri') != 'https://oauth2.googleapis.com/token'
                        or 'https://www.googleapis.com/auth/gmail.send' not in credential.get('scopes', [])
                        or not all(credential.get(k) for k in ('client_id', 'client_secret', 'refresh_token'))
                        or not message.to or message.cc or message.bcc
                        or any(not isinstance(part, MIMEPart) or part.get_content_type() != 'image/png'
                               or part.get('Content-ID') != '<anuvadak-logo>'
                               or part.get_content_disposition() != 'inline' for part in message.attachments)):
                    raise EmailDeliveryError('Email delivery is unavailable')
                token_response = requests.post('https://oauth2.googleapis.com/token', data={
                    'client_id': credential['client_id'], 'client_secret': credential['client_secret'],
                    'refresh_token': credential['refresh_token'], 'grant_type': 'refresh_token',
                }, timeout=self.timeout, allow_redirects=False)
                if token_response.status_code != 200:
                    raise EmailDeliveryError('Email delivery is unavailable')
                access_token = token_response.json().get('access_token')
                if not isinstance(access_token, str) or not access_token:
                    raise EmailDeliveryError('Email delivery is unavailable')
                raw = base64.urlsafe_b64encode(message.message().as_bytes()).decode('ascii')
                response = requests.post('https://gmail.googleapis.com/gmail/v1/users/me/messages/send',
                    headers={'Authorization': f'Bearer {access_token}'}, json={'raw': raw},
                    timeout=self.timeout, allow_redirects=False)
                if not 200 <= response.status_code < 300:
                    raise EmailDeliveryError('Email delivery is unavailable')
                sent += 1
            except (requests.RequestException, EmailDeliveryError, OSError, ValueError, TypeError, KeyError):
                if not self.fail_silently:
                    raise EmailDeliveryError('Email delivery is unavailable') from None
        return sent


class BrevoEmailBackend(BaseEmailBackend):
    """Send through Brevo once per message, with no automatic retries."""

    def __init__(self, api_key='', timeout=10, fail_silently=False, **kwargs):
        super().__init__(**kwargs)
        self.api_key = api_key
        self.timeout = timeout
        self.fail_silently = fail_silently

    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages or ():
            try:
                sender = parseaddr(message.from_email)[1]
                recipients = [parseaddr(address)[1] for address in message.to]
                if not self.api_key or not sender or not recipients or not all(recipients):
                    raise EmailDeliveryError('Email delivery is unavailable')
                if message.cc or message.bcc or message.attachments:
                    raise EmailDeliveryError('Unsupported email message')
                payload = {'sender': {'email': sender}, 'to': [{'email': address} for address in recipients],
                           'subject': message.subject, 'textContent': message.body}
                html_parts = [part.content for part in getattr(message, 'alternatives', []) if part.mimetype == 'text/html']
                if html_parts:
                    payload['htmlContent'] = html_parts[0]
                response = requests.post(
                    'https://api.brevo.com/v3/smtp/email',
                    headers={'api-key': self.api_key, 'accept': 'application/json'},
                    json=payload,
                    timeout=self.timeout, allow_redirects=False,
                )
                if not 200 <= response.status_code < 300:
                    raise EmailDeliveryError('Email delivery is unavailable')
                sent += 1
            except (requests.RequestException, EmailDeliveryError):
                if not self.fail_silently:
                    raise EmailDeliveryError('Email delivery is unavailable') from None
        return sent
