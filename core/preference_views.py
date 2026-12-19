"""User-scoped preference pages and the fast theme toggle endpoint."""

import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST
from django.utils.http import url_has_allowed_host_and_scheme

from .config import feature_enabled, has, settings as config_settings
from .forms import PreferencesForm
from .models import Setting
from .preferences import (
    LANGUAGE_CHOICES,
    PREFERENCE_DEFAULTS,
    THEME_CHOICES,
    preferences_for,
)
from .values import ScopeType, ValueType


def _save_preference(user, short_name, value):
    key = f"ui.{short_name}"
    Setting.objects.update_or_create(
        key=key,
        scope_type=ScopeType.USER,
        scope_id=user.pk,
        defaults={
            "value": value,
            "value_type": ValueType.BOOL if short_name == "data_light" else ValueType.STR,
            "updated_by": user,
        },
    )


def settings_context(user, *, preferences_form=None, notification_form=None):
    """Build the single Settings-page context for either preferences form."""
    from notifications.forms import NotificationPreferencesForm
    from notifications.models import NotificationAddress

    preferences = preferences_for(user)
    quiet_hours = config_settings.get(
        "notifications.quiet_hours",
        scope=user,
        default={"start": "21:00", "end": "07:00"},
    )
    if not isinstance(quiet_hours, dict):
        quiet_hours = {"start": "21:00", "end": "07:00"}
    notification_form = notification_form or NotificationPreferencesForm(
        initial={
            "email": user.email,
            "reminders_enabled": config_settings.get(
                "notifications.email_enabled", scope=user, default=False
            ),
            "reminder_time": config_settings.get(
                "notifications.reminder_time", scope=user, default="19:00"
            ),
            "quiet_start": quiet_hours.get("start", "21:00"),
            "quiet_end": quiet_hours.get("end", "07:00"),
        }
    )
    return {
        "form": preferences_form or PreferencesForm(initial=preferences),
        "api_tokens_enabled": feature_enabled("rest_api", user=user)
        and has(user, "api.token.create"),
        "exports_enabled": feature_enabled("exports", user=user),
        "imports_enabled": feature_enabled("imports", user=user),
        "calendar_enabled": feature_enabled("calendar", user=user),
        "pomodoro_enabled": feature_enabled("pomodoro", user=user),
        "tasks_enabled": feature_enabled("tasks", user=user),
        "preferences": preferences,
        "timezone_offer": preferences["timezone"] == PREFERENCE_DEFAULTS["ui.timezone"],
        "analytics_enabled": config_settings.get(
            "analytics.enabled", scope=user, default=True
        ),
        "notification_form": notification_form,
        "notification_address": NotificationAddress.objects.filter(
            user=user, email__iexact=user.email
        ).first(),
    }


@login_required
def settings_page(request):
    """Show and save the authenticated learner's preferences."""
    preferences = preferences_for(request.user)
    form = PreferencesForm(initial=preferences)
    if request.method == "POST":
        form = PreferencesForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                for name, value in form.cleaned_data.items():
                    _save_preference(request.user, name, value)
            messages.success(request, "Your preferences were saved.")
            return redirect("core:settings")
    return render(
        request,
        "core/settings.html",
        settings_context(request.user, preferences_form=form),
    )


@login_required
@require_POST
def set_theme(request):
    """Persist an allowed theme and notify HTMX listeners without navigation."""
    theme = request.POST.get("theme", "")
    if theme not in {value for value, _ in THEME_CHOICES}:
        return HttpResponse("Invalid theme.", status=422)
    _save_preference(request.user, "theme", theme)
    if not getattr(request, "htmx", False):
        return redirect("core:settings")
    return HttpResponse(
        status=204,
        headers={"HX-Trigger": json.dumps({"theme-changed": {"theme": theme}})},
    )


@require_POST
def set_language(request):
    """Store an authenticated user's language or set it for a public visitor."""
    language = request.POST.get("language", "")
    if language not in {value for value, _label in LANGUAGE_CHOICES}:
        return HttpResponse("Invalid language.", status=422)
    redirect_to = request.POST.get("next", "/")
    if not url_has_allowed_host_and_scheme(
        redirect_to, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        redirect_to = "/"
    if request.user.is_authenticated:
        _save_preference(request.user, "language", language)
        response = HttpResponseRedirect(redirect_to)
    else:
        response = HttpResponseRedirect(redirect_to)
        response.set_cookie(
            "django_language",
            language,
            max_age=60 * 60 * 24 * 365,
            secure=request.is_secure(),
            httponly=False,
            samesite="Lax",
        )
    return response
