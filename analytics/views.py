"""Authenticated, owner-scoped analytics endpoints."""

import time
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.shortcuts import render
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_POST

from core.config import feature_enabled, has
from core.models import Setting
from core.values import ScopeType, ValueType
from learning_logs.models import Entry

from .aggregation import aggregate_current_day
from .events import record_event
from .models import LearningEvent
from .dashboard import dashboard_data

BEACON_LIMIT_PER_MINUTE = 60


@login_required
def dashboard(request):
    """Render the learner's private dashboard and its HTMX stats fragment."""
    if not feature_enabled('dashboard', user=request.user):
        return HttpResponse(status=404)
    period = request.GET.get('period', '30')
    if period not in {'7', '30', '90'}:
        period = '30'
    # G2.1 keeps today's local-day aggregate fresh on demand; dashboard_data
    # itself reads only DailyAggregate rows for all displayed totals.
    aggregate_current_day(request.user)
    context = dashboard_data(request.user, period)
    context['progress_charts'] = feature_enabled('progress_charts', user=request.user)
    template = 'analytics/fragments/_dashboard_stats.html' if request.headers.get('HX-Request') == 'true' else 'analytics/dashboard.html'
    response = render(request, template, context)
    patch_vary_headers(response, ('HX-Request',))
    return response


def _within_beacon_limit(user):
    bucket = int(time.time() // 60)
    key = f'analytics:beacon:{user.pk}:{bucket}'
    if cache.add(key, 1, timeout=120):
        return True
    try:
        return cache.incr(key) <= BEACON_LIMIT_PER_MINUTE
    except ValueError:
        return cache.add(key, 1, timeout=120)


@login_required
@require_POST
def beacon(request):
    """Accept one small, retry-safe event without accepting learner content."""
    if not _within_beacon_limit(request.user):
        return HttpResponse(status=429)
    kind = request.POST.get('kind', '')
    if kind not in {LearningEvent.ENTRY_OPENED, LearningEvent.STUDY_TIME}:
        return HttpResponse('Unsupported event kind.', status=400)
    if not has(request.user, 'entry.view'):
        return HttpResponse(status=404)
    try:
        event_id = UUID(request.POST.get('event_id', ''))
        entry_id = int(request.POST.get('entry_id', ''))
    except (TypeError, ValueError, AttributeError):
        return HttpResponse('Invalid event payload.', status=400)
    entry = get_object_or_404(
        Entry.objects.select_related('topic'),
        pk=entry_id,
        topic__owner=request.user,
        topic__deleted_at__isnull=True,
    )
    duration = None
    if kind == LearningEvent.STUDY_TIME:
        try:
            duration = int(request.POST.get('duration_s', ''))
        except (TypeError, ValueError):
            return HttpResponse('Invalid event payload.', status=400)
        if duration < 0:
            return HttpResponse('Invalid event payload.', status=400)
    elif request.POST.get('duration_s'):
        return HttpResponse('Invalid event payload.', status=400)
    try:
        record_event(
            request.user,
            kind,
            content=entry,
            duration_s=duration,
            event_id=event_id,
        )
    except ValidationError:
        return HttpResponse('Invalid event payload.', status=400)
    return HttpResponse(status=204)


@login_required
@require_POST
def set_tracking(request):
    """Persist the learner's explicit analytics opt-out preference."""
    raw = request.POST.get('enabled')
    if raw not in {'true', 'false'}:
        return HttpResponse('Choose whether study tracking is enabled.', status=422)
    Setting.objects.update_or_create(
        key='analytics.enabled',
        scope_type=ScopeType.USER,
        scope_id=request.user.pk,
        defaults={
            'value': raw == 'true',
            'value_type': ValueType.BOOL,
            'updated_by': request.user,
        },
    )
    return redirect('core:settings')
