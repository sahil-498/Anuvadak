"""Require a signed Google ID token in allauth's server-side OAuth flow."""
import time
import jwt
import requests
from allauth.socialaccount.internal import jwtkit
from allauth.socialaccount.providers.google.views import (
    CERTS_URL, ID_TOKEN_ISSUER, GoogleOAuth2Adapter, _verify_and_decode,
)
from allauth.socialaccount.providers.oauth2.client import OAuth2Error
from allauth.socialaccount.providers.oauth2.views import OAuth2CallbackView, OAuth2LoginView


class GoogleExchangeError(OAuth2Error):
    pass


class GoogleVerificationError(OAuth2Error):
    pass


class GoogleClockError(GoogleVerificationError):
    pass


class GoogleAudienceError(GoogleVerificationError):
    pass


class GoogleConnectionError(OAuth2Error):
    pass


class VerifiedGoogleAdapter(GoogleOAuth2Adapter):
    def get_access_token_data(self, *args, **kwargs):
        try:
            return super().get_access_token_data(*args, **kwargs)
        except requests.RequestException as exc:
            raise GoogleConnectionError() from exc
        except OAuth2Error as exc:
            raise GoogleExchangeError() from exc

    def _decode_id_token(self, app, id_token):
        try:
            return self._verify_id_token(app, id_token)
        except requests.RequestException as exc:
            raise GoogleConnectionError() from exc
        except (OAuth2Error, jwt.InvalidTokenError) as exc:
            cause = exc
            for _ in range(4):
                if isinstance(cause, (jwt.ExpiredSignatureError, jwt.ImmatureSignatureError, jwt.InvalidIssuedAtError)):
                    raise GoogleClockError() from exc
                if isinstance(cause, jwt.InvalidAudienceError):
                    raise GoogleAudienceError() from exc
                cause = cause.__cause__
                if cause is None:
                    break
            raise GoogleVerificationError() from exc

    def _verify_id_token(self, app, id_token):
        try:
            if jwt.get_unverified_header(id_token).get('alg') != 'RS256':
                raise OAuth2Error('Unsupported Google ID token algorithm')
        except jwt.InvalidTokenError as exc:
            raise OAuth2Error('Invalid Google ID token') from exc
        try:
            data = _verify_and_decode(app, id_token, verify_signature=True)
        except OAuth2Error as exc:
            if not isinstance(exc.__cause__, jwt.ImmatureSignatureError):
                raise
            if not jwt.get_unverified_header(id_token).get('kid'):
                raise
            # Google and the portal clock can differ by a few seconds. Retry
            # only the issued-at check with a bounded tolerance; expiration,
            # not-before, signature, issuer and audience remain strict.
            alg, key = jwtkit.fetch_key(id_token, CERTS_URL, jwtkit.lookup_kid_pem_x509_certificate)
            if alg != 'RS256':
                raise OAuth2Error('Unsupported Google ID token algorithm') from exc
            data = jwt.decode(id_token, key=key, algorithms=['RS256'],
                              issuer=ID_TOKEN_ISSUER, audience=app.client_id,
                              options={'verify_iat': False, 'require': ['iat', 'exp']})
            issued = data.get('iat')
            if isinstance(issued, bool) or not isinstance(issued, (int, float)) or issued > time.time() + 10:
                raise jwt.ImmatureSignatureError('Invalid issued-at time') from exc
            jwtkit.verify_jti(data)
        if any(isinstance(data.get(key), bool) or not isinstance(data.get(key), (int, float)) for key in ('iat', 'exp')):
            raise OAuth2Error('Google ID token is missing required timestamps')
        audience = data.get('aud')
        if (isinstance(audience, list) and len(audience) > 1 and data.get('azp') != app.client_id) or (data.get('azp') and data['azp'] != app.client_id):
            raise OAuth2Error('Invalid Google authorized party')
        return data


google_login = OAuth2LoginView.adapter_view(VerifiedGoogleAdapter)
google_callback = OAuth2CallbackView.adapter_view(VerifiedGoogleAdapter)
