"""Login-protected consent and quota status endpoints."""

from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods

from core.config import feature_enabled, has, settings as app_settings
from .features import capability_enabled

from .gateway import DEFAULT_DAILY_BUDGET, _effective_setting
from .models import AIConsent
from .schemas import CAPABILITIES


def _enabled(user, flag):
    capability = {
        'ai_recommendations': 'recommend', 'ai_gap_analysis': 'gaps',
        'ai_objectives': 'objectives',
    }.get(flag)
    return capability is not None and capability_enabled(user, capability, feature_flag=flag)


def _status(user):
    enabled = feature_enabled('ai', user=user)
    configured = app_settings.get('ai.enabled_capabilities', scope=user, default=list(CAPABILITIES))
    capabilities = [
        capability for capability in CAPABILITIES
        if enabled and isinstance(configured, (list, tuple)) and capability in configured
    ]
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


@login_required
@require_http_methods(['GET', 'POST'])
def recommendations(request):
    from core.config import settings as app_settings
    from learning_logs.models import Entry, Topic
    from .models import Embedding, Recommendation
    from .recommendations import (
        active_recommendations, dismiss_recommendation, persist_recommendations,
    )

    if not _enabled(request.user, 'ai_recommendations'):
        return HttpResponse(status=404)
    if request.method == 'POST':
        if request.POST.get('action') == 'dismiss':
            row = get_object_or_404(Recommendation, pk=request.POST.get('id'), user=request.user)
            dismiss_recommendation(row)
            return redirect('llm:recommendations')
        topics = list(Topic.objects.filter(owner=request.user, deleted_at__isnull=True).order_by('-date_added')[:20])
        topic_ids = [topic.pk for topic in topics]
        entries = list(Entry.objects.filter(
            topic__owner=request.user, topic__deleted_at__isnull=True,
            deleted_at__isnull=True, topic_id__in=topic_ids,
        ).select_related('topic').order_by('-updated_at')[:40])
        from datetime import timedelta
        from django.db.models import Count
        from django.utils import timezone
        from django.contrib.contenttypes.models import ContentType
        from analytics.models import LearningEvent
        recent_events = LearningEvent.objects.filter(
            user=request.user, occurred_at__gte=timezone.now() - timedelta(days=14),
        ).order_by('-occurred_at', '-pk')
        recent_counts = {row['kind']: row['total'] for row in recent_events.values('kind').annotate(total=Count('pk'))}
        # Event rows contain no entry text; only the recent activity counts cross
        # the model boundary as profile context.
        topic_type = ContentType.objects.get_for_model(Topic)
        entry_type = ContentType.objects.get_for_model(Entry)
        activity_rows = list(recent_events.filter(
            content_type_id__in=(topic_type.pk, entry_type.pk),
        ).values('kind', 'content_type_id', 'object_id', 'occurred_at')[:50])
        activity_topic_ids = {row['object_id'] for row in activity_rows if row['content_type_id'] == topic_type.pk}
        activity_entry_ids = {row['object_id'] for row in activity_rows if row['content_type_id'] == entry_type.pk}
        live_activity_topics = set(Topic.objects.filter(
            owner=request.user, deleted_at__isnull=True, pk__in=activity_topic_ids,
        ).values_list('pk', flat=True))
        live_activity_entries = set(Entry.objects.filter(
            topic__owner=request.user, topic__deleted_at__isnull=True,
            deleted_at__isnull=True, pk__in=activity_entry_ids,
        ).values_list('pk', flat=True))
        activity_events = []
        for event in activity_rows:
            kind = 'topic' if event['content_type_id'] == topic_type.pk else 'entry'
            if event['object_id'] not in (live_activity_topics if kind == 'topic' else live_activity_entries):
                continue
            activity_events.append({
                'kind': event['kind'], 'content_type': kind,
                'object_id': event['object_id'], 'date': event['occurred_at'].date().isoformat(),
            })
        profile = {
            'topics': len(topics), 'entries': len(entries),
            'activity_14d': recent_counts, 'recent_events': activity_events,
        }
        embedded = list(Embedding.objects.filter(user=request.user).order_by('-updated_at')[:30])
        if embedded:
            dimension = len(embedded[0].vector)
            centroid = [sum(float(row.vector[index]) for row in embedded) / len(embedded)
                        for index in range(dimension)]
            from .storage import nearest_neighbors
            neighbors = nearest_neighbors(request.user, centroid, limit=20)
            profile['related_content'] = [
                {'content_type': row.content_type.model, 'object_id': row.object_id}
                for row in neighbors
            ]
        recent = ([{'content_type': 'topic', 'object_id': t.pk, 'title': t.text[:200]} for t in topics]
                  + [{'content_type': 'entry', 'object_id': e.pk,
                      'title': (e.title.strip() or 'Untitled entry')[:200],
                      'topic': e.topic.text[:200]} for e in entries])[:100]
        from . import gateway
        result = gateway.call(request.user, 'recommend', {'profile': profile, 'recent': recent})
        if result.get('ok'):
            saved = persist_recommendations(request.user, result['result']['recommendations'])
            if saved:
                messages.success(request, _('Study recommendations are ready.'))
            else:
                messages.info(request, _('There are no new study recommendations right now.'))
        else:
            messages.error(request, _('Recommendations could not be generated. Check AI availability and consent, then try again.'))
        return redirect('llm:recommendations')
    try:
        count = min(20, max(1, int(app_settings.get('ai.recommendation_count', default=5))))
    except (TypeError, ValueError, OverflowError):
        count = 5
    rows = active_recommendations(request.user, limit=count)
    return render(request, 'llm/recommendations.html', {'recommendations': rows})


@login_required
@require_http_methods(['GET', 'POST'])
def knowledge_gaps(request):
    from core.config import settings as app_settings
    from .models import KnowledgeGap
    from .recommendations import dismiss_gap, refresh_knowledge_gaps

    if not _enabled(request.user, 'ai_gap_analysis'):
        return HttpResponse(status=404)
    if request.method == 'POST':
        gap = get_object_or_404(KnowledgeGap, pk=request.POST.get('id'), user=request.user)
        dismiss_gap(gap)
        return redirect('llm:gaps')
    threshold = app_settings.get('ai.gap_severity_threshold', default=0.6)
    try:
        threshold = min(1.0, max(0.0, float(threshold)))
    except (TypeError, ValueError, OverflowError):
        threshold = 0.6
    refresh_knowledge_gaps(request.user, threshold=threshold)
    gaps = KnowledgeGap.objects.filter(
        user=request.user, dismissed_at__isnull=True,
        topic__owner=request.user, topic__deleted_at__isnull=True,
        severity__gte=threshold,
    ).select_related('topic')
    return render(request, 'llm/gaps.html', {'gaps': gaps})


@login_required
@require_http_methods(['GET', 'POST'])
def objectives(request, topic_id):
    from learning_logs.models import Topic
    from .models import LearningObjective

    topic = get_object_or_404(Topic, pk=topic_id, owner=request.user, deleted_at__isnull=True)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'generate':
            if not _enabled(request.user, 'ai_objectives'):
                return HttpResponse(status=404)
            from . import gateway
            result = gateway.call(request.user, 'objectives', {'topic_text': topic.text[:12000]})
            if result.get('ok'):
                for text in result['result']['objectives']:
                    LearningObjective.objects.get_or_create(
                        user=request.user, topic=topic, text=text.strip(), source=LearningObjective.Source.AI,
                        status=LearningObjective.Status.SUGGESTED,
                    )
                messages.success(request, _('Objective suggestions are ready for review.'))
            else:
                messages.error(request, _('Objective suggestions could not be generated. Check AI availability and consent, then try again.'))
        elif action == 'add':
            text = request.POST.get('text', '').strip()
            if text:
                LearningObjective.objects.create(user=request.user, topic=topic, text=text[:500])
        elif action == 'accept':
            objective = get_object_or_404(LearningObjective, pk=request.POST.get('id'), user=request.user, topic=topic)
            objective.status = LearningObjective.Status.ACCEPTED
            objective.save(update_fields=['status'])
        elif action == 'edit':
            objective = get_object_or_404(LearningObjective, pk=request.POST.get('id'), user=request.user, topic=topic)
            text = request.POST.get('text', '').strip()
            if text:
                objective.text = text[:500]
                objective.status = LearningObjective.Status.ACCEPTED
                objective.save(update_fields=['text', 'status'])
        elif action == 'delete':
            LearningObjective.objects.filter(pk=request.POST.get('id'), user=request.user, topic=topic).delete()
        return redirect('llm:objectives', topic_id=topic.pk)
    rows = LearningObjective.objects.filter(user=request.user, topic=topic)
    return render(request, 'llm/objectives.html', {
        'topic': topic, 'objectives': rows,
        'ai_objectives_enabled': _enabled(request.user, 'ai_objectives'),
    })


@login_required
@require_GET
def ai_usage(request):
    from datetime import timedelta
    from .models import LLMAudit, LLMCostAlert

    since = timezone.now() - timedelta(days=30)
    rows = LLMAudit.objects.filter(user=request.user, created_at__gte=since)
    summary = rows.aggregate(
        calls=Count('pk'), cached=Count('pk', filter=Q(cached=True)),
        input_tokens=Sum('input_tokens'), output_tokens=Sum('output_tokens'),
        estimated_cost=Sum('cost_estimate'),
    )
    summary['cache_rate'] = (summary['cached'] / summary['calls']) if summary['calls'] else 0
    try:
        budget = float(app_settings.get('ai.cost_budget_usd', scope=request.user, default=0.0))
        fraction = float(app_settings.get('ai.cost_alert_fraction', scope=request.user, default=0.8))
    except (TypeError, ValueError, OverflowError):
        budget, fraction = 0.0, 0.8
    budget_alert = bool(
        budget > 0 and 0 < fraction <= 1 and summary['estimated_cost'] is not None
        and float(summary['estimated_cost']) >= budget * fraction
    )
    recorded_alert = LLMCostAlert.objects.filter(
        user=request.user, alert_day__gte=timezone.localdate() - timedelta(days=30),
    ).first()
    budget_alert = budget_alert or recorded_alert is not None
    daily = rows.annotate(day=TruncDate('created_at')).values('day').annotate(
        calls=Count('pk'), input_tokens=Sum('input_tokens'), output_tokens=Sum('output_tokens'),
        estimated_cost=Sum('cost_estimate'),
    ).order_by('-day')
    response = render(request, 'llm/usage.html', {
        'summary': summary, 'daily': daily, 'budget_alert': budget_alert,
        'recorded_alert': recorded_alert,
    })
    response['Cache-Control'] = 'no-store'
    return response


@login_required
@require_GET
def ai_costs(request):
    from datetime import timedelta
    from .models import AIQualityRun, LLMAudit

    if not has(request.user, 'llm.costs.view'):
        return HttpResponse(status=404)
    since = timezone.now() - timedelta(days=30)
    rows = LLMAudit.objects.filter(created_at__gte=since)
    summary = rows.aggregate(
        calls=Count('pk'), cached=Count('pk', filter=Q(cached=True)),
        input_tokens=Sum('input_tokens'), output_tokens=Sum('output_tokens'),
        estimated_cost=Sum('cost_estimate'),
    )
    summary['cache_rate'] = (summary['cached'] / summary['calls']) if summary['calls'] else 0
    daily = rows.annotate(day=TruncDate('created_at')).values(
        'day', 'capability', 'user__username',
    ).annotate(calls=Count('pk'), input_tokens=Sum('input_tokens'),
               output_tokens=Sum('output_tokens'), estimated_cost=Sum('cost_estimate')).order_by('-day', 'capability')
    bars = list(rows.annotate(day=TruncDate('created_at')).values('day').annotate(calls=Count('pk')).order_by('day'))
    max_calls = max((row['calls'] for row in bars), default=1)
    for row in bars:
        row['percentage'] = round(row['calls'] * 100 / max_calls)
    quality_runs = AIQualityRun.objects.order_by(
        'capability', '-created_at', '-pk',
    ).distinct('capability')
    response = render(request, 'llm/costs.html', {
        'summary': summary, 'daily': daily, 'daily_bars': bars,
        'quality_runs': quality_runs,
    })
    response['Cache-Control'] = 'no-store'
    return response
