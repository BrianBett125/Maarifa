from django import forms
from django.utils.translation import gettext_lazy as _


class AccountDeletionForm(forms.Form):
    confirmation = forms.CharField(label=_("Type DELETE MY ACCOUNT to confirm"), max_length=32)
    password = forms.CharField(
        label=_("Current password"), strip=False, required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    code = forms.CharField(
        label=_("Authenticator code"), strip=False, required=False,
        max_length=16, widget=forms.TextInput(attrs={"autocomplete": "one-time-code"}),
    )

