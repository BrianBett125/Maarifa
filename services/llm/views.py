"""Login-protected consent and quota status endpoints."""

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from core.config import feature_enabled, settings as app_settings

from .gateway import DEFAULT_DAILY_BUDGET, _effective_setting
from .models import AIConsent
from .schemas import CAPABILITIES


def _status(user):
    enabled = feature_enabled('ai', user=user)
    capabilities = app_settings.get('ai.enabled_capabilities', default=list(CAPABILITIES))
    consent = AIConsent.objects.filter(user=user).first()
    daily_limit = _effective_setting('ai.daily_call_budget', user, DEFAULT_DAILY_BUDGET)
    day_key = f'llm:daily:{user.pk}:{timezone.localdate().isoformat()}'
    try:
        used = cache.get(day_key) or 0
    except Exception:
        used = daily_limit
    return {
        'enabled': enabled,
        'consented': bool(consent and consent.granted),
        'capabilities': capabilities if enabled else [],
        'daily_budget': daily_limit,
        'daily_used': used,
        'daily_remaining': max(0, daily_limit - used),
    }


@login_required
@require_GET
def ai_status(request):
    response = JsonResponse(_status(request.user))
    response['Cache-Control'] = 'no-store'
    return response


@login_required
@require_http_methods(['GET', 'POST'])
def ai_consent(request):
    if request.method == 'POST':
        granted = request.POST.get('consent') == 'yes'
        consent, _ = AIConsent.objects.get_or_create(user=request.user)
        if granted:
            consent.accepted_at = timezone.now()
            consent.revoked_at = None
        else:
            consent.revoked_at = timezone.now()
        consent.save(update_fields=['accepted_at', 'revoked_at', 'updated_at'])
        return redirect('llm:consent')
    return render(request, 'llm/consent.html', _status(request.user))
