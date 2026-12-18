"""Scheduled analytics maintenance tasks."""

import logging

from celery import shared_task

from .aggregation import rebuild_aggregates
from .reports import generate_weekly_reports
from .retention import rebuild_retention

@shared_task(name='analytics.tasks.rollup_daily_aggregates')
def rollup_daily_aggregates():
    """Recompute stored local-day totals from the event source of truth."""
    return rebuild_aggregates()


@shared_task(name='analytics.tasks.compute_retention')
def compute_retention():
    """Rebuild each user's recent retention snapshots nightly."""
    return rebuild_retention()


@shared_task(name='analytics.tasks.generate_weekly_reports')
def generate_reports():
    """Hourly sweep for reports whose local delivery window is open."""
    try:
        count = generate_weekly_reports()
    except Exception:
        logging.getLogger('analytics.reports').exception('weekly_report_generation_failed')
        raise
    return count


@shared_task(name='analytics.tasks.deliver_weekly_report', autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={'max_retries': 4})
def deliver_weekly_report(report_id):
    """Email an opted-in user's report through the existing sender contract."""
    from django.db import transaction
    from notifications.client import deliver
    from notifications.models import NotificationAddress, ReminderDelivery
    from notifications.rendering import rendered_email
    from core.config import settings as config_settings
    from .models import LearningEvent, Report

    report = Report.objects.select_related('user').get(pk=report_id)
    user = report.user
    if not config_settings.get('notifications.email_enabled', scope=user, default=False):
        return False
    address = NotificationAddress.objects.filter(user=user, verified_at__isnull=False, bounced_at__isnull=True).first()
    if address is None or address.email.casefold() != user.email.casefold():
        return False
    delivery, _ = ReminderDelivery.objects.get_or_create(user=user, local_date=report.period_start, kind='weekly.report')
    with transaction.atomic():
        delivery = ReminderDelivery.objects.select_for_update().get(pk=delivery.pk)
        if delivery.status == ReminderDelivery.SENT:
            return True
        if delivery.attempts >= 5:
            return False
        delivery.status = ReminderDelivery.SENDING
        delivery.attempts += 1
        delivery.save(update_fields=['status', 'attempts'])
    topics = LearningEvent.objects.filter(user=user, occurred_at__date__gte=report.period_start, occurred_at__date__lte=report.period_end, content_type__isnull=False).values('content_type_id', 'object_id').distinct().count()
    message = rendered_email('report.weekly', {
        'user_name': user.get_short_name() or user.get_username(),
        'entries_added': report.payload.get('entries', 0),
        'minutes_studied': report.payload.get('minutes', 0),
        'topics_touched': topics,
    }, recipient=address.email, idempotency_key=delivery.idempotency_key)
    if message is None:
        ReminderDelivery.objects.filter(pk=delivery.pk).update(status=ReminderDelivery.FAILED, failure_code='template_missing')
        return False
    try:
        provider_id = deliver(**message)
    except Exception:
        logging.getLogger('analytics.reports').exception('weekly_report_delivery_failed', extra={'report_id': report.pk, 'user_id': user.pk})
        ReminderDelivery.objects.filter(pk=delivery.pk).update(status=ReminderDelivery.FAILED, failure_code='delivery_failed')
        raise
    delivery.mark_sent(provider_id)
    delivery.save(update_fields=['status', 'provider_message_id', 'failure_code', 'sent_at'])
    return True
