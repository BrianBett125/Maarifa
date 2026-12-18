"""Validated learner controls for reminder delivery."""

from django import forms
from django.utils.translation import gettext_lazy as _


class NotificationPreferencesForm(forms.Form):
    email = forms.EmailField(label=_("Email address"), max_length=254, required=False)
    reminders_enabled = forms.BooleanField(
        label=_("Email me study and due-review reminders"),
        help_text=_("Due-review reminders are sent only when enough cards are waiting and you have not reviewed today."),
        required=False,
    )
    reminder_time = forms.TimeField(
        label=_("Reminder time"),
        input_formats=["%H:%M"],
        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
    )
    quiet_start = forms.TimeField(
        label=_("Quiet hours start"),
        input_formats=["%H:%M"],
        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
    )
    quiet_end = forms.TimeField(
        label=_("Quiet hours end"),
        input_formats=["%H:%M"],
        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("reminders_enabled") and not cleaned.get("email"):
            self.add_error(
                "email", _("Add an email address before enabling reminders.")
            )
        return cleaned
