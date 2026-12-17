"""Aggregate-backed streak, milestone, and goal calculations."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.config import settings
from core.preferences import preferences_for

from .models import DailyAggregate, Goal, Milestone


def streak_snapshot(user, *, now=None):
    """Calculate a forgiving streak from local aggregate dates.

    The current local day is considered in progress through the configurable
    grace window. Outside it, an inactive current day consumes a rest day.
    Historical gaps consume the weekly rest allowance; weeks follow local
    calendar dates, so DST days never alter the day count.
    """
    now = now or timezone.now()
    zone = ZoneInfo(preferences_for(user)['timezone'])
    local_today = now.astimezone(zone).date()
    grace = max(0, int(settings.get('analytics.streak_grace_hours', default=6)))
    rest_days = max(0, min(6, int(settings.get('analytics.streak_rest_days_per_week', default=1))))
    rows = list(DailyAggregate.objects.filter(user=user, events__gt=0).values_list('date', flat=True))
    active = set(rows)
    if not active:
        return {'current': 0, 'best': 0, 'active_dates': active}
    # During the post-midnight grace window, keep the streak anchored on the
    # previous completed local day instead of counting today as a missed day.
    local_now = now.astimezone(zone)
    within_grace = (local_now - datetime.combine(local_today, time.min, tzinfo=zone)).total_seconds() < grace * 3600
    cursor = local_today if local_today in active or not within_grace else local_today - timedelta(days=1)
    streak = 0
    rests_by_week = {}
    while cursor >= min(active):
        if cursor in active:
            streak += 1
        else:
            iso = cursor.isocalendar()
            key = (iso.year, iso.week)
            rests_by_week[key] = rests_by_week.get(key, 0) + 1
            if rests_by_week[key] > rest_days:
                break
        cursor -= timedelta(days=1)
    # Best streak uses the same allowance, without the current-day grace.
    best = run = 0
    rests_by_week = {}
    cursor = min(active)
    while cursor <= max(active):
        if cursor in active:
            run += 1
        else:
            iso = cursor.isocalendar()
            key = (iso.year, iso.week)
            rests_by_week[key] = rests_by_week.get(key, 0) + 1
            if rests_by_week[key] > rest_days:
                best = max(best, run)
                run = 0
                rests_by_week = {}
        best = max(best, run)
        cursor += timedelta(days=1)
    return {'current': streak, 'best': best, 'active_dates': active}


def configured_milestones(user):
    """Create newly qualified threshold rows idempotently and return history."""
    thresholds = settings.get('analytics.milestones', default={'streak_days': [7, 30, 100], 'total_minutes': [600, 3000]})
    snapshot = streak_snapshot(user)
    if not isinstance(thresholds, dict):
        thresholds = {}
    minutes = DailyAggregate.objects.filter(user=user).aggregate(total=Sum('minutes'))['total'] or 0
    achieved = []
    for kind, value in [('streak_days', snapshot['best']), ('total_minutes', minutes)]:
        for threshold in thresholds.get(kind, []):
            try:
                threshold = int(threshold)
            except (TypeError, ValueError):
                continue
            if threshold > 0 and value >= threshold:
                achieved.append((kind, threshold))
    with transaction.atomic():
        for kind, value in achieved:
            Milestone.objects.get_or_create(user=user, kind=kind, value=value)
    return list(Milestone.objects.filter(user=user))


def goal_progress(user, *, now=None):
    """Return active goals with progress for the user's local day or week."""
    now = now or timezone.now()
    local_today = now.astimezone(ZoneInfo(preferences_for(user)['timezone'])).date()
    start = local_today - timedelta(days=local_today.weekday())
    values = list(DailyAggregate.objects.filter(user=user, date__gte=start, date__lte=local_today).values('date', 'minutes', 'entries_written', 'reviews'))
    result = []
    for goal in Goal.objects.filter(user=user, active=True):
        rows = values if goal.period == 'weekly' else [row for row in values if row['date'] == local_today]
        key = {'minutes': 'minutes', 'entries': 'entries_written', 'reviews': 'reviews'}[goal.metric]
        current = sum(row[key] for row in rows)
        percent = min(100, int(current * 100 / goal.target))
        result.append({'goal': goal, 'current': current, 'percent': percent, 'dasharray': round(percent * 2.64, 1)})
    return result
