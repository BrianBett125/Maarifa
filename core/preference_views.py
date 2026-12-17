"""User-scoped preference pages and the fast theme toggle endpoint."""

import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .config import settings as config_settings
from .forms import PreferencesForm
from .models import Setting
from .preferences import PREFERENCE_DEFAULTS, THEME_CHOICES, preferences_for
from .values import ScopeType, ValueType


def _save_preference(user, short_name, value):
    key = f'ui.{short_name}'
    Setting.objects.update_or_create(
        key=key,
        scope_type=ScopeType.USER,
        scope_id=user.pk,
        defaults={
            'value': value,
            'value_type': ValueType.STR,
            'updated_by': user,
        },
    )


@login_required
def settings_page(request):
    """Show and save the authenticated learner's preferences."""
    preferences = preferences_for(request.user)
    form = PreferencesForm(initial=preferences)
    if request.method == 'POST':
        form = PreferencesForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                for name, value in form.cleaned_data.items():
                    _save_preference(request.user, name, value)
            messages.success(request, 'Your preferences were saved.')
            return redirect('core:settings')
    return render(request, 'core/settings.html', {
        'form': form,
        'preferences': preferences,
        'timezone_offer': preferences['timezone'] == PREFERENCE_DEFAULTS['ui.timezone'],
        'analytics_enabled': config_settings.get(
            'analytics.enabled', scope=request.user, default=True
        ),
    })


@login_required
@require_POST
def set_theme(request):
    """Persist an allowed theme and notify HTMX listeners without navigation."""
    theme = request.POST.get('theme', '')
    if theme not in {value for value, _ in THEME_CHOICES}:
        return HttpResponse('Invalid theme.', status=422)
    _save_preference(request.user, 'theme', theme)
    if not getattr(request, 'htmx', False):
        return redirect('core:settings')
    return HttpResponse(
        status=204,
        headers={'HX-Trigger': json.dumps({'theme-changed': {'theme': theme}})},
    )
