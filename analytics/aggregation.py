"""Timezone-aware, idempotent daily aggregate computation."""

from datetime import date, datetime, time, timedelta, timezone as datetime_timezone
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Count, Q, Sum

from core.preferences import preferences_for

from .models import DailyAggregate, LearningEvent


def _zone_for(user):
    return ZoneInfo(preferences_for(user)['timezone'])


def _local_day_bounds(day, zone):
    start_local = datetime.combine(day, time.min, tzinfo=zone)
    end_local = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    return (
        start_local.astimezone(datetime_timezone.utc),
        end_local.astimezone(datetime_timezone.utc),
    )


def aggregate_user_day(user, day):
    """Recompute one learner's aggregate from the immutable source events."""
    if not isinstance(day, date):
        raise TypeError('day must be a date')
    start_utc, end_utc = _local_day_bounds(day, _zone_for(user))
    facts = LearningEvent.objects.filter(
        user=user,
        occurred_at__gte=start_utc,
        occurred_at__lt=end_utc,
    ).aggregate(
        events=Count('pk'),
        duration_s=Sum('duration_s'),
        entries_written=Count(
            'pk', filter=Q(kind__in=[LearningEvent.ENTRY_CREATED, LearningEvent.ENTRY_EDITED])
        ),
        reviews=Count('pk', filter=Q(kind=LearningEvent.REVIEW_GRADED)),
    )
    values = {
        'minutes': int(facts['duration_s'] or 0) // 60,
        'events': facts['events'],
        'entries_written': facts['entries_written'],
        'reviews': facts['reviews'],
    }
    if values['events'] == 0:
        # Empty days cannot be reconstructed from the event log. Avoid storing
        # a zero row that a full rebuild would necessarily remove.
        DailyAggregate.objects.filter(user=user, date=day).delete()
        return DailyAggregate(user=user, date=day, **values)
    with transaction.atomic():
        aggregate, _ = DailyAggregate.objects.update_or_create(
            user=user,
            date=day,
            defaults=values,
        )
    return aggregate


def aggregate_current_day(user, *, now=None):
    """Refresh and return today's row using the learner's active time zone."""
    now = now or datetime.now(datetime_timezone.utc)
    day = now.astimezone(_zone_for(user)).date()
    return aggregate_user_day(user, day)


def rebuild_aggregates(*, user_ids=None, start_date=None, end_date=None):
    """Recompute aggregate rows from all events, including late arrivals.

    The selected users' existing rows are removed first, then every observed
    local day is reinserted. A transaction makes each user's replacement atomic.
    """
    if user_ids is None:
        users = set(
            LearningEvent.objects.order_by().values_list('user_id', flat=True).distinct()
        )
        users.update(
            DailyAggregate.objects.order_by().values_list('user_id', flat=True).distinct()
        )
    else:
        users = {int(value) for value in user_ids}
    users = sorted(users)
    total = 0
    from django.contrib.auth import get_user_model

    user_model = get_user_model()
    for user_id in users:
        user = user_model.objects.get(pk=user_id)
        zone = _zone_for(user)
        by_day = {}
        rows = (
            LearningEvent.objects.filter(user_id=user_id)
            .order_by('occurred_at', 'pk')
            .values('occurred_at', 'kind', 'duration_s')
            .iterator(chunk_size=2000)
        )
        for row in rows:
            local_day = row['occurred_at'].astimezone(zone).date()
            if start_date is not None and local_day < start_date:
                continue
            if end_date is not None and local_day > end_date:
                continue
            facts = by_day.setdefault(
                local_day,
                {'events': 0, 'duration_s': 0, 'entries_written': 0, 'reviews': 0},
            )
            facts['events'] += 1
            facts['duration_s'] += row['duration_s'] or 0
            facts['entries_written'] += int(
                row['kind'] in {LearningEvent.ENTRY_CREATED, LearningEvent.ENTRY_EDITED}
            )
            facts['reviews'] += int(row['kind'] == LearningEvent.REVIEW_GRADED)
        with transaction.atomic():
            selected = DailyAggregate.objects.filter(user_id=user_id)
            if start_date is not None:
                selected = selected.filter(date__gte=start_date)
            if end_date is not None:
                selected = selected.filter(date__lte=end_date)
            selected.delete()
            DailyAggregate.objects.bulk_create([
                DailyAggregate(
                    user=user,
                    date=day,
                    minutes=facts['duration_s'] // 60,
                    events=facts['events'],
                    entries_written=facts['entries_written'],
                    reviews=facts['reviews'],
                )
                for day, facts in sorted(by_day.items())
            ])
            total += len(by_day)
    return total
