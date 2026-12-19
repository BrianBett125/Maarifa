"""Authenticated, owner-scoped analytics endpoints."""

import json
import time
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django import forms
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.shortcuts import render
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_POST
from django.utils.translation import gettext as _

from core.config import feature_enabled, has, settings
from services.llm.features import capability_enabled
from core.models import Setting
from core.values import ScopeType, ValueType
from learning_logs.models import Entry

from .aggregation import aggregate_current_day
from .events import record_event
from .models import Goal, LearningEvent, Milestone
from .dashboard import dashboard_data
from .goals import configured_milestones, goal_progress, streak_snapshot
from .retention import retention_chart_context, weakest_topics
from .models import RetentionMetric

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
    context['upcoming_tasks'] = None
    if feature_enabled('tasks', user=request.user):
        from django.db.models import F
        from productivity.models import Task

        context['upcoming_tasks'] = Task.objects.filter(
            user=request.user, workflow_state__is_terminal=False,
        ).select_related('workflow_state').order_by(
            F('due_at').asc(nulls_last=True), '-created_at',
        )[:5]
    context['progress_charts'] = feature_enabled('progress_charts', user=request.user)
    context['ai_recommendations_enabled'] = capability_enabled(
        request.user, 'recommend', feature_flag='ai_recommendations',
    )
    context['ai_gaps_enabled'] = capability_enabled(
        request.user, 'gaps', feature_flag='ai_gap_analysis',
    )
    context['ai_recommendations'] = []
    if context['ai_recommendations_enabled']:
        from services.llm.recommendations import active_recommendations
        context['ai_recommendations'] = active_recommendations(
            request.user, limit=settings.get('ai.recommendation_count', default=5),
        )
    context['needs_review_items'] = None
    if feature_enabled('streaks', user=request.user):
        context['streak'] = streak_snapshot(request.user)
        context['milestones'] = configured_milestones(request.user)
    if feature_enabled('goals', user=request.user):
        context['goal_progress'] = goal_progress(request.user)
    if feature_enabled('flashcards', user=request.user):
        context['retention_chart'] = retention_chart_context(
            request.user, chart_id='dashboard-retention'
        )
        context['weakest_topics'] = weakest_topics(request.user)
    if (
        feature_enabled('self_assessment', user=request.user)
        and has(request.user, 'self_assessment.manage')
    ):
        from assessment.needs_review import needs_review_items
        context['needs_review_items'] = needs_review_items(request.user)
    template = 'analytics/fragments/_dashboard_stats.html' if request.headers.get('HX-Request') == 'true' else 'analytics/dashboard.html'
    response = render(request, template, context)
    patch_vary_headers(response, ('HX-Request',))
    return response


@login_required
def retention(request):
    """Render an owner-scoped retention chart fragment for all, deck, or topic."""
    if not feature_enabled('flashcards', user=request.user):
        return HttpResponse(status=404)
    scope = request.GET.get('scope', RetentionMetric.Scope.ALL)
    if scope == RetentionMetric.Scope.ALL:
        scope_id = None
    elif scope == RetentionMetric.Scope.DECK:
        from assessment.models import Deck
        try:
            scope_id = int(request.GET.get('scope_id', ''))
        except (TypeError, ValueError):
            return HttpResponse(status=404)
        if not Deck.objects.filter(pk=scope_id, owner=request.user).exists():
            return HttpResponse(status=404)
    elif scope == RetentionMetric.Scope.TOPIC:
        from learning_logs.models import Topic
        try:
            scope_id = int(request.GET.get('scope_id', ''))
        except (TypeError, ValueError):
            return HttpResponse(status=404)
        if not Topic.objects.filter(pk=scope_id, owner=request.user).exists():
            return HttpResponse(status=404)
    else:
        return HttpResponse('Invalid retention scope.', status=400)
    context = retention_chart_context(
        request.user, scope=scope, scope_id=scope_id,
        chart_id=f'retention-{scope}-{scope_id or "all"}',
    )
    template = 'analytics/fragments/_retention_chart.html'
    return render(request, template, context)


@login_required
def weak_topics(request):
    if not feature_enabled('flashcards', user=request.user):
        return HttpResponse(status=404)
    return render(request, 'analytics/fragments/_weak_topics.html', {
        'weakest_topics': weakest_topics(request.user),
    })


class GoalForm(forms.ModelForm):
    class Meta:
        model = Goal
        fields = ('metric', 'target', 'period')
        labels = {'metric': _('Measure'), 'target': _('Target'), 'period': _('Period')}
        widgets = {'target': forms.NumberInput(attrs={'min': 1, 'max': 100000})}

    def clean_target(self):
        target = self.cleaned_data['target']
        if not 1 <= target <= 100000:
            raise forms.ValidationError(_('Choose a target between 1 and 100000.'))
        return target


@login_required
def goals(request):
    if not feature_enabled('goals', user=request.user):
        return HttpResponse(status=404)
    maximum = max(1, min(100, int(settings.get('goals.max_per_user', default=5))))
    form = GoalForm(request.POST or None)
    if request.method == 'POST':
        if Goal.objects.filter(user=request.user).count() >= maximum:
            form.add_error(None, _('You have reached the maximum number of goals.'))
        elif form.is_valid():
            goal = form.save(commit=False)
            goal.user = request.user
            goal.save()
            return redirect('analytics:goals')
    response = render(request, 'analytics/goals.html', {
        'form': form, 'goals': goal_progress(request.user),
        'paused_goals': Goal.objects.filter(user=request.user, active=False),
        'max_goals': maximum,
    })
    patch_vary_headers(response, ('HX-Request',))
    return response


@login_required
@require_POST
def goal_toggle(request, goal_id):
    if not feature_enabled('goals', user=request.user):
        return HttpResponse(status=404)
    goal = get_object_or_404(Goal, pk=goal_id, user=request.user)
    goal.active = not goal.active
    goal.save(update_fields=['active'])
    return redirect('analytics:goals')


@login_required
@require_POST
def goal_delete(request, goal_id):
    if not feature_enabled('goals', user=request.user):
        return HttpResponse(status=404)
    get_object_or_404(Goal, pk=goal_id, user=request.user).delete()
    return redirect('analytics:goals')


@login_required
@require_POST
def milestone_seen(request, milestone_id):
    if not feature_enabled('streaks', user=request.user):
        return HttpResponse(status=404)
    milestone = get_object_or_404(Milestone, pk=milestone_id, user=request.user)
    if not milestone.seen:
        Milestone.objects.filter(pk=milestone.pk, seen=False).update(seen=True)
    if request.headers.get('HX-Request') == 'true':
        response = HttpResponse(status=204)
        response['HX-Trigger'] = json.dumps({'milestone-seen': {'id': milestone.pk}})
    else:
        response = redirect('dashboard:dashboard')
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


@login_required
def reports(request):
    if not feature_enabled('weekly_reports', user=request.user):
        return HttpResponse(status=404)
    from .models import Report
    return render(request, 'analytics/reports.html', {'reports': Report.objects.filter(user=request.user)[:52]})


@login_required
def report_detail(request, report_id):
    if not feature_enabled('weekly_reports', user=request.user):
        return HttpResponse(status=404)
    from .models import Report
    report = get_object_or_404(Report, pk=report_id, user=request.user)
    return render(request, 'analytics/report.html', {'report': report})


def health_ready(request):
    from django.http import JsonResponse
    from .observability import health_checks
    checks = health_checks()
    response = JsonResponse({'status': 'ok' if all(checks.values()) else 'unavailable', 'checks': checks}, status=200 if all(checks.values()) else 503)
    return response


def metrics(request):
    import hmac
    import os
    from django.http import HttpResponse
    from .observability import request_metrics
    token = os.environ.get('METRICS_TOKEN', '')
    supplied = request.headers.get('Authorization', '').removeprefix('Bearer ')
    if not token or not hmac.compare_digest(supplied, token):
        return HttpResponse('Unauthorized', status=401)
    count, latency = request_metrics()
    from .models import TaskExecution
    body = f'# TYPE http_requests_total counter\nhttp_requests_total {count}\n# TYPE http_request_duration_seconds_sum counter\nhttp_request_duration_seconds_sum {latency:.6f}\n'
    from django.db.models import Count
    from ll_project.celery import app as celery_app
    for row in TaskExecution.objects.values('status').annotate(total=Count('pk')):
        body += f'celery_task_outcomes_total{{status="{row["status"]}"}} {row["total"]}\n'
    try:
        inspector = celery_app.control.inspect(timeout=1)
        reserved = inspector.reserved() or {}
        active = inspector.active() or {}
        depth = sum(len(items) for items in reserved.values()) + sum(len(items) for items in active.values())
    except Exception:
        depth = -1
    body += f'celery_queue_depth {depth}\n'
    return HttpResponse(body, content_type='text/plain; version=0.0.4')


@login_required
def system_status(request):
    if not request.user.is_staff:
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden()
    from core.models import ScheduleConfig
    from .models import TaskExecution
    from .observability import health_checks
    return render(request, 'analytics/system_status.html', {
        'checks': health_checks(),
        'schedules': ScheduleConfig.objects.all(),
        'tasks': TaskExecution.objects.all(),
    })
