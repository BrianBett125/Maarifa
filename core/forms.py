"""Validation for the learner-facing preference controls."""

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms

from .preferences import DENSITY_CHOICES, LANGUAGE_CHOICES, THEME_CHOICES


class PreferencesForm(forms.Form):
    theme = forms.ChoiceField(choices=THEME_CHOICES)
    language = forms.ChoiceField(choices=LANGUAGE_CHOICES)
    timezone = forms.CharField(max_length=100, help_text='Use an IANA time zone, such as Africa/Nairobi.')
    density = forms.ChoiceField(choices=DENSITY_CHOICES)
    data_light = forms.BooleanField(required=False, label='Data-light mode')

    def clean_timezone(self):
        value = self.cleaned_data['timezone'].strip()
        try:
            ZoneInfo(value)
        except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
            raise forms.ValidationError(
                'Enter a valid IANA time zone, such as Africa/Nairobi.'
            ) from exc
        return value
