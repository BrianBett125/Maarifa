"""Owner-scoped dashboard data assembled from daily aggregates and live content."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db.models import Count, Q, Subquery
from django.utils import timezone

from core.config import workflow_for
from core.preferences import preferences_for
from learning_logs.models import Entry

from .models import DailyAggregate, LearningEvent

PERIOD_DAYS = {'7': 7, '30': 30, '90': 90}


def dashboard_data(user, period='30', *, now=None):
    """Return a bounded dashboard snapshot; analytics totals come from rollups."""
    period = period if period in PERIOD_DAYS else '30'
    zone = ZoneInfo(preferences_for(user)['timezone'])
    now = timezone.now() if now is None else now
    today = now.astimezone(zone).date()
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)

    period_start = today - timedelta(days=PERIOD_DAYS[period] - 1)
    heatmap_start = today - timedelta(days=52 * 7 + today.weekday())
    # One bounded rollup read supplies the dashboard totals, period bars and
    # heatmap. No aggregate is recomputed from the immutable event stream here.
    aggregate_rows = list(
        DailyAggregate.objects.filter(user=user, date__gte=heatmap_start, date__lte=today)
        .order_by('date').values('date', 'minutes', 'events', 'entries_written')
    )
    total_by_day = {row['date']: row['minutes'] for row in aggregate_rows}
    period_totals = [row for row in aggregate_rows if period_start <= row['date'] <= today]
    by_day = {row['date']: row for row in period_totals}

    entry_workflow = workflow_for('entry')
    states = sorted(entry_workflow.states, key=lambda state: (state.order, state.name))
    state_positions = {state.name: index for index, state in enumerate(states)}
    initial_name = entry_workflow.initial.name if entry_workflow.initial else ''
    entry_rows = list(
        Entry.objects.filter(topic__owner=user, topic__deleted_at__isnull=True)
        .values('topic_id', 'topic__text', 'topic__date_added', 'workflow_state__name')
        .annotate(entry_count=Count('pk')).order_by()
    )
    grouped = {}
    for row in entry_rows:
        topic_id = row['topic_id']
        item = grouped.setdefault(topic_id, {
            'topic': {'pk': topic_id, 'text': row['topic__text']},
            'date_added': row['topic__date_added'], 'sum': 0.0, 'count': 0,
        })
        name = row['workflow_state__name'] or initial_name
        index = state_positions.get(name, 0)
        denominator = max(len(states) - 1, 1)
        item['sum'] += row['entry_count'] * 100.0 * index / denominator
        item['count'] += row['entry_count']
    topics = sorted(
        grouped.values(), key=lambda item: (item['date_added'], item['topic']['pk']), reverse=True
    )[:5]
    progress = [
        {'topic': item['topic'], 'percent': round(item['sum'] / item['count']) if item['count'] else 0,
         'dasharray': round((item['sum'] / item['count'] if item['count'] else 0) * 2.64, 1),
         'entry_count': item['count']}
        for item in topics
    ]
    last_opened = (
        LearningEvent.objects.filter(user=user, kind=LearningEvent.ENTRY_OPENED)
        .filter(
            content_type__app_label=Entry._meta.app_label,
            content_type__model=Entry._meta.model_name,
        ).order_by('-occurred_at', '-pk').values('object_id')[:1]
    )
    recent_ids = Entry.objects.filter(
        topic__owner=user, topic__deleted_at__isnull=True
    ).order_by('-updated_at', '-pk').values('pk')[:5]
    entries = list(
        Entry.objects.filter(topic__owner=user, topic__deleted_at__isnull=True)
        .filter(Q(pk__in=Subquery(recent_ids)) | Q(pk__in=Subquery(last_opened)))
        .annotate(last_opened_id=Subquery(last_opened))
        .select_related('topic').order_by('-updated_at', '-pk')
    )
    recent = entries[:5]
    continue_entry = next(
        (entry for entry in entries if entry.pk == entry.last_opened_id), None
    )
    if continue_entry is None:
        continue_entry = recent[0] if recent else None

    heatmap = total_by_day
    weeks = []
    for week_index in range(53):
        days = []
        for weekday in range(7):
            day = heatmap_start + timedelta(days=week_index * 7 + weekday)
            minutes = heatmap.get(day, 0)
            days.append({'date': day, 'minutes': minutes, 'level': min(4, minutes // 15),
                         'x': week_index * 14, 'y': weekday * 14})
        weeks.append(days)

    weekly = {}
    for row in period_totals:
        start_day = row['date'] - timedelta(days=row['date'].weekday())
        weekly[start_day] = weekly.get(start_day, 0) + row['minutes']
    max_week = max(weekly.values(), default=0)
    weekly_bars = [
        {'date': start, 'minutes': minutes,
         'height': round(minutes * 100 / max_week) if max_week else 0}
        for start, minutes in sorted(weekly.items())
    ]

    return {
        'period': period,
        'period_days': PERIOD_DAYS[period],
        'minutes_today': total_by_day.get(today, 0),
        'minutes_week': sum(value for day, value in total_by_day.items() if week_start <= day <= today),
        'minutes_month': sum(value for day, value in total_by_day.items() if month_start <= day <= today),
        'entries_written': sum(row['entries_written'] for row in period_totals),
        'activity_days': len(by_day),
        'daily_rows': [
            {'date': period_start + timedelta(days=i), 'minutes': by_day.get(period_start + timedelta(days=i), {}).get('minutes', 0),
             'events': by_day.get(period_start + timedelta(days=i), {}).get('events', 0)}
            for i in range(PERIOD_DAYS[period])
        ],
        'weeks': weeks,
        'weekly_bars': weekly_bars,
        'progress': progress,
        'recent_entries': recent,
        'continue_entry': continue_entry,
        'has_activity': bool(aggregate_rows or recent),
    }
