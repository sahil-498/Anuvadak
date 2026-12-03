"""Google identity policy layered over allauth's OAuth callback validation."""
from django.contrib.auth import get_user_model
from django.shortcuts import render
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.account.models import EmailAddress


class PortalSocialAccountAdapter(DefaultSocialAccountAdapter):
    def on_authentication_error(self, request, provider, error=None, exception=None, extra_context=None):
        from web.google_oauth import (GoogleAudienceError, GoogleClockError, GoogleConnectionError,
                                      GoogleExchangeError, GoogleVerificationError)
        messages = {
            GoogleConnectionError: 'Google could not be reached securely. Check the server internet connection and try again.',
            GoogleExchangeError: 'Google did not accept the sign-in request. Check the Google client configuration and try again.',
            GoogleVerificationError: 'The Google sign-in response could not be verified. Please try again.',
            GoogleClockError: 'The Google sign-in response has an invalid time. Check the server date and time and try again.',
            GoogleAudienceError: 'The Google sign-in response was issued for a different client. Check the Google sign-in client configuration.',
        }
        if extra_context is not None:
            extra_context['diagnostic_message'] = messages.get(type(exception), '')
        return super().on_authentication_error(request, provider, error, exception, extra_context)


    def pre_social_login(self, request, sociallogin):
        data = sociallogin.account.extra_data
        if (sociallogin.account.provider != 'google' or data.get('iss') != 'https://accounts.google.com'
                or not isinstance(data.get('sub'), str) or not data['sub']
                or data['sub'] != sociallogin.account.uid or data.get('email_verified') is not True
                or not isinstance(data.get('email'), str) or not data['email']):
            raise ImmediateHttpResponse(render(request, 'socialaccount/authentication_error.html', status=403))
        if not sociallogin.is_existing:
            existing = get_user_model().objects.filter(email__iexact=data['email'])
            email_addresses = EmailAddress.objects.filter(email__iexact=data['email'])
            if request.user.is_authenticated and sociallogin.state.get('process') == 'connect':
                existing = existing.exclude(pk=request.user.pk)
                email_addresses = email_addresses.exclude(user_id=request.user.pk)
            if existing.exists() or email_addresses.exists():
                raise ImmediateHttpResponse(render(request, 'socialaccount/authentication_error.html', {'account_exists': True}, status=403))
