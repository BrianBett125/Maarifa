"""Rebuildable observed retention snapshots from review history."""

from collections import defaultdict
from datetime import datetime, time, timedelta, timezone as dt_timezone
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from core.config import settings
from core.preferences import preferences_for
from assessment.models import Card, Deck, ReviewLog

from .models import RetentionMetric


def retention_window_days(user=None):
    value = settings.get('retention.window_days', scope=user, default=30)
    try:
        value = int(value)
    except (TypeError, ValueError, OverflowError):
        return 30
    return min(365, max(1, value))


def _local_midnight(day, zone):
    return datetime.combine(day, time.min, tzinfo=zone)


def _ratio(successes, total):
    if not total:
        return None
    return (Decimal(successes) / Decimal(total)).quantize(
        Decimal('0.0001'), rounding=ROUND_HALF_UP
    )


@transaction.atomic
def rebuild_retention(user=None, *, now=None):
    """Rebuild trailing-window daily observations; stable dates make reruns idempotent."""
    now = now or timezone.now()
    users = [user] if user is not None else get_user_model().objects.order_by('pk').iterator(chunk_size=500)
    rebuilt = 0
    for current_user in users:
        zone = ZoneInfo(preferences_for(current_user)['timezone'])
        local_today = now.astimezone(zone).date()
        window_days = retention_window_days(current_user)
        first_snapshot = local_today - timedelta(days=window_days - 1)
        first_review_day = first_snapshot - timedelta(days=window_days - 1)
        range_start = _local_midnight(first_review_day, zone).astimezone(dt_timezone.utc)
        range_end = _local_midnight(local_today + timedelta(days=1), zone).astimezone(dt_timezone.utc)

        # Scope membership is resolved through the card's current deck/topic; review
        # outcomes and dates themselves come only from ReviewLog.
        decks = list(Deck.objects.filter(owner=current_user).values_list('pk', 'topic_id'))
        scope_keys = {(RetentionMetric.Scope.ALL, None)}
        scope_keys.update((RetentionMetric.Scope.DECK, deck_id) for deck_id, _ in decks)
        scope_keys.update(
            (RetentionMetric.Scope.TOPIC, topic_id)
            for _, topic_id in decks if topic_id is not None
        )

        daily = defaultdict(lambda: [0, 0])
        logs = ReviewLog.objects.filter(
            session__owner=current_user,
            state_before=Card.State.REVIEW,
            undone_at__isnull=True,
            reviewed_at__gte=range_start,
            reviewed_at__lt=range_end,
        ).values_list(
            'reviewed_at', 'grade', 'scope_deck_id', 'scope_topic_id',
            'card__deck_id', 'card__deck__topic_id', 'card__deck__owner_id',
        )
        for (reviewed_at, grade, snapshot_deck_id, snapshot_topic_id,
             current_deck_id, current_topic_id, current_owner_id) in logs.iterator(chunk_size=2000):
            if snapshot_deck_id is None:
                # Defensive fallback for hand-authored legacy logs; only use the
                # live relation when it still belongs to this session owner.
                if current_owner_id != current_user.pk:
                    continue
                deck_id, topic_id = current_deck_id, current_topic_id
            else:
                deck_id, topic_id = snapshot_deck_id, snapshot_topic_id
            local_day = reviewed_at.astimezone(zone).date()
            keys = [(RetentionMetric.Scope.ALL, None), (RetentionMetric.Scope.DECK, deck_id)]
            if topic_id is not None:
                keys.append((RetentionMetric.Scope.TOPIC, topic_id))
            success = int(grade in {ReviewLog.Grade.GOOD, ReviewLog.Grade.EASY})
            for key in keys:
                scope_keys.add(key)
                totals = daily[(key, local_day)]
                totals[0] += success
                totals[1] += 1

        snapshots = []
        totals = {key: [0, 0] for key in scope_keys}
        for day_offset in range(window_days):
            review_day = first_review_day + timedelta(days=day_offset)
            for key in scope_keys:
                success_count, sample_count = daily[(key, review_day)]
                totals[key][0] += success_count
                totals[key][1] += sample_count
        for snapshot_day_offset in range(window_days):
            snapshot_day = first_snapshot + timedelta(days=snapshot_day_offset)
            for scope, scope_id in sorted(scope_keys, key=lambda key: (key[0], key[1] or 0)):
                successes, samples = totals[(scope, scope_id)]
                snapshots.append(RetentionMetric(
                    user=current_user,
                    scope=scope,
                    scope_id=scope_id,
                    retention=_ratio(successes, samples),
                    sample_count=samples,
                    success_count=successes,
                    window_days=window_days,
                    # This is a stable local-day anchor, not the job's wall clock.
                    computed_at=_local_midnight(snapshot_day, zone).astimezone(dt_timezone.utc),
                ))
            if snapshot_day_offset + 1 < window_days:
                outgoing_day = first_review_day + timedelta(days=snapshot_day_offset)
                incoming_day = snapshot_day + timedelta(days=1)
                for key in scope_keys:
                    outgoing_successes, outgoing_samples = daily[(key, outgoing_day)]
                    incoming_successes, incoming_samples = daily[(key, incoming_day)]
                    totals[key][0] += incoming_successes - outgoing_successes
                    totals[key][1] += incoming_samples - outgoing_samples

        keep_ids = []
        for snapshot in snapshots:
            metric, _ = RetentionMetric.objects.update_or_create(
                user=current_user,
                scope=snapshot.scope,
                scope_id=snapshot.scope_id,
                computed_at=snapshot.computed_at,
                defaults={
                    'retention': snapshot.retention,
                    'sample_count': snapshot.sample_count,
                    'success_count': snapshot.success_count,
                    'window_days': snapshot.window_days,
                },
            )
            keep_ids.append(metric.pk)
        RetentionMetric.objects.filter(user=current_user).exclude(pk__in=keep_ids).delete()
        rebuilt += len(snapshots)
    return rebuilt


def retention_series(user, *, scope=RetentionMetric.Scope.ALL, scope_id=None, now=None):
    """Return the latest configured window of daily snapshots for a single owner."""
    now = now or timezone.now()
    zone = ZoneInfo(preferences_for(user)['timezone'])
    window_days = retention_window_days(user)
    today = now.astimezone(zone).date()
    since = _local_midnight(today - timedelta(days=window_days - 1), zone).astimezone(dt_timezone.utc)
    rows = RetentionMetric.objects.filter(
        user=user, scope=scope, scope_id=scope_id, window_days=window_days,
        computed_at__gte=since, computed_at__lte=now,
    ).order_by('computed_at')
    return window_days, list(rows)


def retention_chart_context(user, *, scope=RetentionMetric.Scope.ALL, scope_id=None,
                            chart_id='retention-chart', now=None):
    """Prepare numeric SVG coordinates and accessible tabular observations."""
    now = now or timezone.now()
    zone = ZoneInfo(preferences_for(user)['timezone'])
    today = now.astimezone(zone).date()
    window_days, rows = retention_series(user, scope=scope, scope_id=scope_id, now=now)
    row_by_day = {
        row.computed_at.astimezone(zone).date(): row for row in rows
    }
    first_day = today - timedelta(days=window_days - 1)
    observations = []
    for offset in range(window_days):
        day = first_day + timedelta(days=offset)
        row = row_by_day.get(day)
        percent = None if row is None or row.retention is None else int(
            (row.retention * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        )
        observations.append({
            'date': day,
            'percent': percent,
            'has_data': percent is not None,
            'sample_count': row.sample_count if row is not None else 0,
            'row': row,
        })
    points = []
    for index, observation in enumerate(observations):
        x = 44 + round(540 * index / max(window_days - 1, 1)) if window_days > 1 else 314
        y = None if observation['percent'] is None else round(178 - 1.62 * observation['percent'], 2)
        points.append({**observation, 'x': x, 'y': y})
    segments = []
    segment = []
    for point in points:
        if point['percent'] is None:
            if len(segment) > 1:
                segments.append(' '.join(f"{item['x']},{item['y']}" for item in segment))
            segment = []
            continue
        if segment and (point['date'] - segment[-1]['date']).days > 1:
            if len(segment) > 1:
                segments.append(' '.join(f"{item['x']},{item['y']}" for item in segment))
            segment = []
        segment.append(point)
    if len(segment) > 1:
        segments.append(' '.join(f"{item['x']},{item['y']}" for item in segment))
    observed = [point for point in points if point['percent'] is not None]
    return {
        'chart_id': chart_id,
        'window_days': window_days,
        'points': points,
        'first': observed[0] if observed else None,
        'latest': observed[-1] if observed else None,
        'observed_count': len(observed),
        'first_date': points[0]['date'] if points else None,
        'last_date': points[-1]['date'] if points else None,
        'line_segments': segments,
    }


def weakest_topics(user, *, now=None):
    """Return topic metrics from the latest snapshot, ranked by retention then count."""
    now = now or timezone.now()
    zone = ZoneInfo(preferences_for(user)['timezone'])
    today_anchor = _local_midnight(now.astimezone(zone).date(), zone).astimezone(dt_timezone.utc)
    topics = list(RetentionMetric.objects.filter(
        user=user, scope=RetentionMetric.Scope.TOPIC, computed_at=today_anchor,
        retention__isnull=False,
    ).order_by('retention', '-sample_count', 'scope_id'))
    from learning_logs.models import Topic
    topic_map = {topic.pk: topic for topic in Topic.objects.filter(owner=user, pk__in=[row.scope_id for row in topics])}
    result = []
    for metric in topics:
        topic = topic_map.get(metric.scope_id)
        if topic is None:
            continue
        card_count = Card.objects.filter(deck__owner=user, deck__topic=topic).count()
        result.append({
            'metric': metric, 'topic': topic, 'card_count': card_count,
            'retention_percent': int((metric.retention * 100).quantize(
                Decimal('1'), rounding=ROUND_HALF_UP
            )),
        })
    return result
