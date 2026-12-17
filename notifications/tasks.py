"""Verification and opt-in goal reminder jobs."""

from datetime import datetime, time
import os
from urllib.parse import quote
from zoneinfo import ZoneInfo

from celery import shared_task
from django.conf import settings as django_settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from analytics.goals import goal_progress
from core.config import settings as config_settings
from core.preferences import preferences_for

from .client import deliver
from .models import NotificationAddress, ReminderDelivery
from .rendering import rendered_email

VERIFY_SALT = "notifications.verify-email.v1"
UNSUBSCRIBE_SALT = "notifications.unsubscribe.v1"


def _signed_address(address, salt):
    return signing.dumps(
        {"user_id": address.user_id, "email": address.email}, salt=salt
    )


def _absolute(origin, path):
    return origin.rstrip("/") + "/" + path.lstrip("/")


@shared_task(name="notifications.tasks.send_verification")
def send_verification(user_id, origin):
    """Send a short-lived signed confirmation link to the current address."""
    address = (
        NotificationAddress.objects.select_related("user")
        .filter(user_id=user_id)
        .first()
    )
    if (
        address is None
        or not address.email
        or address.email.casefold() != address.user.email.casefold()
        or address.verified_at
    ):
        return False
    now = timezone.now()
    token = _signed_address(address, VERIFY_SALT)
    verify_url = _absolute(origin, f"notifications/verify/{quote(token, safe='')}/")
    message = rendered_email(
        "email.verify",
        {
            "user_name": address.user.get_short_name() or address.user.get_username(),
            "verify_url": verify_url,
        },
        recipient=address.email,
        idempotency_key=f"verify:{address.user_id}:{address.email}:{int(now.timestamp()) // 60}",
    )
    if message is None:
        return False
    provider_id = deliver(**message)
    address.verification_sent_at = now
    address.save(update_fields=["verification_sent_at", "updated_at"])
    return bool(provider_id)


def _parse_clock(value, fallback):
    try:
        return time.fromisoformat(value)
    except (TypeError, ValueError):
        return fallback


def _quiet_time(local_clock, start, end):
    if start == end:
        return True
    if start < end:
        return start <= local_clock < end
    return local_clock >= start or local_clock < end


def reminder_eligible(user, *, now=None):
    """Test opt-in, verification, unmet goal, local window, and quiet hours."""
    now = now or timezone.now()
    if not config_settings.get(
        "notifications.email_enabled", scope=user, default=False
    ):
        return None
    address = NotificationAddress.objects.filter(user=user).first()
    if (
        address is None
        or address.email.casefold() != user.email.casefold()
        or not address.verified_at
        or address.bounced_at
    ):
        return None
    goals = goal_progress(user, now=now)
    unmet = next(
        (item for item in goals if item["current"] < item["goal"].target), None
    )
    if unmet is None:
        return None
    zone = ZoneInfo(preferences_for(user)["timezone"])
    local_now = now.astimezone(zone)
    try:
        reminder_raw = config_settings.get(
            "notifications.reminder_time", scope=user, default="19:00"
        )
        reminder_time = _parse_clock(reminder_raw, time(19, 0))
        quiet_hours = config_settings.get(
            "notifications.quiet_hours",
            scope=user,
            default={"start": "21:00", "end": "07:00"},
        )
        quiet_start = _parse_clock(quiet_hours.get("start"), time(21, 0))
        quiet_end = _parse_clock(quiet_hours.get("end"), time(7, 0))
    except (AttributeError, TypeError):
        return None
    local_clock = local_now.timetz().replace(tzinfo=None)
    target = datetime.combine(local_now.date(), reminder_time, tzinfo=zone)
    age_seconds = (local_now - target).total_seconds()
    if age_seconds < 0 or age_seconds >= 15 * 60:
        return None
    if _quiet_time(local_clock, quiet_start, quiet_end):
        return None
    return {"address": address, "goal": unmet, "local_date": local_now.date()}


@shared_task(name="notifications.tasks.sweep_reminders")
def sweep_reminders():
    """Queue at most one daily reminder for each eligible user."""
    queued = 0
    for address in (
        NotificationAddress.objects.select_related("user")
        .filter(verified_at__isnull=False, bounced_at__isnull=True)
        .iterator(chunk_size=500)
    ):
        eligible = reminder_eligible(address.user)
        if eligible is None:
            continue
        row, created = ReminderDelivery.objects.get_or_create(
            user=address.user,
            local_date=eligible["local_date"],
            kind="goal.reminder",
        )
        if created or (row.status == ReminderDelivery.PENDING and row.attempts == 0):
            deliver_reminder.delay(row.pk)
            queued += 1
    return queued


@shared_task(name="notifications.tasks.deliver_reminder")
def deliver_reminder(delivery_id):
    """Claim a unique daily reminder row, render it, and call the sender."""
    with transaction.atomic():
        row = (
            ReminderDelivery.objects.select_for_update()
            .select_related("user")
            .get(pk=delivery_id)
        )
        if row.status != ReminderDelivery.PENDING or row.attempts:
            return False
        row.status = ReminderDelivery.SENDING
        row.attempts += 1
        row.save(update_fields=["status", "attempts"])
    eligible = reminder_eligible(row.user)
    if eligible is None or eligible["local_date"] != row.local_date:
        ReminderDelivery.objects.filter(pk=row.pk).update(
            status=ReminderDelivery.FAILED, failure_code="no_longer_eligible"
        )
        return False
    address = eligible["address"]
    user_name = row.user.get_short_name() or row.user.get_username()
    origin = os.environ.get("PUBLIC_BASE_URL", "")
    if not origin and django_settings.DEBUG:
        origin = "http://localhost:8000"
    if not origin.startswith("https://") and not django_settings.DEBUG:
        ReminderDelivery.objects.filter(pk=row.pk).update(
            status=ReminderDelivery.FAILED, failure_code="public_origin_missing"
        )
        return False
    unsubscribe_token = _signed_address(address, UNSUBSCRIBE_SALT)
    unsubscribe_url = _absolute(
        origin, f"notifications/unsubscribe/{quote(unsubscribe_token, safe='')}/"
    )
    context = {
        "user_name": user_name,
        "topic_title": "your learning goal",
        "unsubscribe_url": unsubscribe_url,
    }
    try:
        message = rendered_email(
            "reminder.due",
            context,
            recipient=address.email,
            idempotency_key=row.idempotency_key,
        )
        if message is None:
            ReminderDelivery.objects.filter(pk=row.pk).update(
                status=ReminderDelivery.FAILED, failure_code="template_missing"
            )
            return False
        provider_id = deliver(**message)
    except (
        Exception
    ) as exc:  # provider failures are persisted without message or address data
        code = getattr(exc, "code", "")
        ReminderDelivery.objects.filter(pk=row.pk).update(
            status=ReminderDelivery.FAILED,
            failure_code=str(code or "delivery_failed")[:40],
        )
        return False
    row.mark_sent(provider_id)
    row.save(update_fields=["status", "provider_message_id", "failure_code", "sent_at"])
    return True
