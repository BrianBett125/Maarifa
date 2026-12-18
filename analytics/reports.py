"""Deterministic weekly report snapshots from local-day aggregates."""
from datetime import datetime, time, timedelta, timezone as datetime_timezone
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from core.config import settings as config_settings
from core.preferences import preferences_for
from learning_logs.models import ContentTag

from .models import DailyAggregate, LearningEvent, Report


def report_payload(user, start, end):
    """Build the versioned report facts for a local inclusive week."""
    rows = DailyAggregate.objects.filter(user=user, date__gte=start, date__lte=end)
    totals = rows.aggregate(minutes=Sum('minutes'), entries=Sum('entries_written'))
    active_days = rows.filter(events__gt=0).count()
    zone = ZoneInfo(preferences_for(user)['timezone'])
    start_utc = datetime.combine(start, time.min, tzinfo=zone).astimezone(datetime_timezone.utc)
    end_utc = datetime.combine(end + timedelta(days=1), time.min, tzinfo=zone).astimezone(datetime_timezone.utc)
    touched = LearningEvent.objects.filter(
        user=user, occurred_at__gte=start_utc, occurred_at__lt=end_utc,
        content_type__isnull=False,
    ).values('content_type_id', 'object_id')
    selector = Q(pk__in=[])
    for pair in touched.iterator(chunk_size=500):
        selector |= Q(content_type_id=pair['content_type_id'], object_id=pair['object_id'])
    top_tags = []
    if selector.children:
        top_tags = [
            {'name': name, 'count': count}
            for name, count in ContentTag.objects.filter(
                selector, tag__owner=user
            , status=ContentTag.Status.ACCEPTED
            ).values_list('tag__name').annotate(count=Count('pk')).order_by('-count', 'tag__name')[:5]
        ]
    from .goals import streak_snapshot
    streak = streak_snapshot(user, now=datetime.combine(end, time(23, 59, 59), tzinfo=zone))['current']
    return {
        'minutes': totals['minutes'] or 0,
        'active_days': active_days,
        'entries': totals['entries'] or 0,
        'completion_changes': 0,
        'streak': streak,
        'top_tags': top_tags,
        'due_reviews': 0,
        'consistency_score': active_days / 7,
        'period_start': start.isoformat(),
        'period_end': end.isoformat(),
    }


def generate_report(user, start, end):
    """Persist exactly one snapshot and queue its email once."""
    payload = report_payload(user, start, end)
    try:
        with transaction.atomic():
            report, created = Report.objects.get_or_create(
                user=user, kind='weekly', period_start=start,
                defaults={'period_end': end, 'payload': payload},
            )
    except IntegrityError:
        report = Report.objects.get(user=user, kind='weekly', period_start=start)
        created = False
    if created:
        from .tasks import deliver_weekly_report
        transaction.on_commit(lambda: deliver_weekly_report.delay(report.pk))
    return report


def generate_weekly_reports(now=None):
    """Hourly sweep generating at 09:00 on each user's configured local weekday."""
    from django.contrib.auth import get_user_model
    now = now or timezone.now()
    target = str(config_settings.get('reports.weekly_send_day', default='sunday')).lower()
    weekdays = {name.lower(): index for index, name in enumerate(
        ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'))}
    if target not in weekdays:
        return 0
    generated = 0
    for user in get_user_model().objects.filter(is_active=True).iterator(chunk_size=500):
        zone = ZoneInfo(preferences_for(user)['timezone'])
        local = now.astimezone(zone)
        if local.weekday() != weekdays[target] or local.hour != 9:
            continue
        end = local.date() - timedelta(days=1)
        generate_report(user, end - timedelta(days=6), end)
        generated += 1
    return generated
