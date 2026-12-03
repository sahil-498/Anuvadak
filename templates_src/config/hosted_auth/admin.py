from django import forms
from django_otp.admin import OTPAdminAuthenticationForm, OTPAdminSite


class HostedAdminAuthenticationForm(OTPAdminAuthenticationForm):
    otp_token = forms.CharField(
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "one-time-code"}),
    )

    def _update_form(self, user):
        super()._update_form(user)
        self.fields["password"].widget.render_value = False

    def clean(self):
        cleaned_data = super().clean()
        if self.get_user() is not None and self.request.user.is_authenticated:
            # Elevating a password-only session must revoke its previous ID.
            self.request.session.cycle_key()
        return cleaned_data


class HostedAdminSite(OTPAdminSite):
    login_form = HostedAdminAuthenticationForm

    def __init__(self, name="admin"):
        super().__init__(name)
