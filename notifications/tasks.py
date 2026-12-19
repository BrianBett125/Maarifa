"""Verification and opt-in goal reminder jobs."""

from datetime import datetime, time
import os
from urllib.parse import quote
from zoneinfo import ZoneInfo

from celery import shared_task
from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from analytics.goals import goal_progress
from assessment.models import Card, ReviewLog
from assessment.review import day_bounds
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
        user=address.user,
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
    if ReminderDelivery.objects.filter(
        user=user, local_date=local_now.date(), kind="revision.reminder"
    ).exists():
        return None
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


def due_review_reminder_eligible(user, *, now=None):
    """Return due-review reminder facts only inside the configured local window."""
    now = now or timezone.now()
    if not config_settings.get("notifications.email_enabled", scope=user, default=False):
        return None
    address = NotificationAddress.objects.filter(user=user).first()
    if (address is None or address.email.casefold() != user.email.casefold()
            or not address.verified_at or address.bounced_at):
        return None
    zone = ZoneInfo(preferences_for(user)["timezone"])
    local_now = now.astimezone(zone)
    if ReminderDelivery.objects.filter(
        user=user, local_date=local_now.date(), kind="goal.reminder"
    ).exists():
        return None
    local_day = local_now.date()
    start, end = day_bounds(local_day, preferences_for(user)["timezone"])
    if ReviewLog.objects.filter(
        session__owner=user, reviewed_at__gte=start, reviewed_at__lt=end,
        reviewed_at__lte=now,
    ).exists():
        return None
    due_cards = Card.objects.filter(
        deck__owner=user,
        state__in=[Card.State.LEARNING, Card.State.REVIEW],
        due_at__lt=end,
    ).filter(Q(buried_until__isnull=True) | Q(buried_until__lte=local_day))
    minimum = config_settings.get("reminders.min_due", scope=user, default=10)
    try:
        minimum = min(5000, max(1, int(minimum)))
    except (TypeError, ValueError, OverflowError):
        minimum = 10
    due_count = due_cards.count()
    if due_count < minimum:
        return None
    try:
        reminder_time = _parse_clock(
            config_settings.get("notifications.reminder_time", scope=user, default="19:00"),
            time(19, 0),
        )
        quiet_hours = config_settings.get(
            "notifications.quiet_hours", scope=user,
            default={"start": "21:00", "end": "07:00"},
        )
        quiet_start = _parse_clock(quiet_hours.get("start"), time(21, 0))
        quiet_end = _parse_clock(quiet_hours.get("end"), time(7, 0))
    except (AttributeError, TypeError):
        return None
    local_clock = local_now.timetz().replace(tzinfo=None)
    target = datetime.combine(local_day, reminder_time, tzinfo=zone)
    if not 0 <= (local_now - target).total_seconds() < 15 * 60:
        return None
    if _quiet_time(local_clock, quiet_start, quiet_end):
        return None
    top_deck = due_cards.values("deck_id", "deck__name").annotate(
        due_count=Count("pk")
    ).order_by("-due_count", "deck__name", "deck_id").first()
    return {
        "address": address, "local_date": local_day, "due_count": due_count,
        "deck_title": top_deck["deck__name"] if top_deck else "your review queue",
    }


@shared_task(name="notifications.tasks.sweep_reminders")
def sweep_reminders():
    """Run the configured daily reminder sweep for goals and due reviews."""
    return _queue_daily_reminders()


@shared_task(name="notifications.tasks.sweep_due_reviews")
def sweep_due_reviews():
    """Queue due-review and goal reminders from the revision sweep schedule."""
    return _queue_daily_reminders()


def _queue_daily_reminders():
    revision_queued = _queue_due_review_reminders()
    goal_queued = _queue_goal_reminders()
    return goal_queued + revision_queued


def _queue_goal_reminders():
    queued = 0
    for address in (
        NotificationAddress.objects.select_related("user")
        .filter(verified_at__isnull=False, bounced_at__isnull=True)
        .iterator(chunk_size=500)
    ):
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=address.user_id)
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


def _queue_due_review_reminders():
    revision_queued = 0
    for address in NotificationAddress.objects.select_related("user").filter(
        verified_at__isnull=False, bounced_at__isnull=True
    ).iterator(chunk_size=500):
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=address.user_id)
            eligible = due_review_reminder_eligible(address.user)
            if eligible is None:
                continue
            row, created = ReminderDelivery.objects.get_or_create(
                user=address.user, local_date=eligible["local_date"], kind="revision.reminder"
            )
            if created or (row.status == ReminderDelivery.PENDING and row.attempts == 0):
                transaction.on_commit(
                    lambda row_id=row.pk: deliver_due_review_reminder.delay(row_id)
                )
                revision_queued += 1
    return revision_queued


@shared_task(name="notifications.tasks.deliver_due_review_reminder")
def deliver_due_review_reminder(delivery_id):
    """Claim and send one idempotent revision email for this user's local day."""
    with transaction.atomic():
        row = ReminderDelivery.objects.select_for_update().select_related("user").get(pk=delivery_id)
        if row.status != ReminderDelivery.PENDING or row.attempts:
            return False
        row.status = ReminderDelivery.SENDING
        row.attempts += 1
        row.save(update_fields=["status", "attempts"])
    eligible = due_review_reminder_eligible(row.user)
    if eligible is None or eligible["local_date"] != row.local_date:
        ReminderDelivery.objects.filter(pk=row.pk).update(
            status=ReminderDelivery.FAILED, failure_code="no_longer_eligible"
        )
        return False
    origin = os.environ.get("PUBLIC_BASE_URL", "")
    if not origin and django_settings.DEBUG:
        origin = "http://localhost:8000"
    if not origin.startswith("https://") and not django_settings.DEBUG:
        ReminderDelivery.objects.filter(pk=row.pk).update(
            status=ReminderDelivery.FAILED, failure_code="public_origin_missing"
        )
        return False
    from django.urls import reverse
    unsubscribe_token = _signed_address(eligible["address"], UNSUBSCRIBE_SALT)
    context = {
        "user_name": row.user.get_short_name() or row.user.get_username(),
        "card_count": eligible["due_count"],
        "deck_title": eligible["deck_title"],
        "review_url": _absolute(origin, reverse("assessment:review")),
        "unsubscribe_url": _absolute(
            origin, f"notifications/unsubscribe/{quote(unsubscribe_token, safe='')}/"
        ),
    }
    try:
        message = rendered_email(
            "reminder.due_review", context, recipient=eligible["address"].email,
            idempotency_key=row.idempotency_key,
            user=row.user,
        )
        if message is None:
            ReminderDelivery.objects.filter(pk=row.pk).update(
                status=ReminderDelivery.FAILED, failure_code="template_missing"
            )
            return False
        provider_id = deliver(**message)
    except Exception as exc:
        code = getattr(exc, "code", "")
        ReminderDelivery.objects.filter(pk=row.pk).update(
            status=ReminderDelivery.FAILED,
            failure_code=str(code or "delivery_failed")[:40],
        )
        return False
    row.mark_sent(provider_id)
    row.save(update_fields=["status", "provider_message_id", "failure_code", "sent_at"])
    return True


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
            user=row.user,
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
