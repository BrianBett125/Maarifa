"""Validated event writes shared by request handlers and future phases."""

from uuid import UUID, uuid4

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import connection
from django.utils import timezone

from core.config import settings
from learning_logs.models import Entry, Topic

from .models import LearningEvent

TRACKABLE_MODELS = (Entry, Topic)
CONFIG_DEFAULTS = {
    'analytics.enabled': True,
    'analytics.min_session_seconds': 30,
    'analytics.max_event_seconds': 1800,
}


def tracking_enabled(user):
    """Resolve the user's opt-out setting, defaulting to enabled."""
    return bool(settings.get('analytics.enabled', scope=user, default=True))


def configuration_for(user):
    """Read the three page-tracking settings in one batched lookup."""
    return settings.get_many(CONFIG_DEFAULTS, scope=user, defaults=CONFIG_DEFAULTS)


def record_event(
    user,
    kind,
    *,
    content=None,
    duration_s=None,
    event_id=None,
    occurred_at=None,
):
    """Create one validated event, returning ``(event, created)``.

    Browser-provided durations are clamped, and event metadata is deliberately
    not accepted here so query text and note contents cannot enter the ledger.
    """
    if not getattr(user, 'is_authenticated', False) or not tracking_enabled(user):
        return None, False
    if kind not in dict(LearningEvent.KIND_CHOICES):
        raise ValidationError({'kind': 'Unsupported learning event kind.'})
    if content is not None:
        if not isinstance(content, TRACKABLE_MODELS):
            raise ValidationError({'content': 'Unsupported event content type.'})
        if isinstance(content, Entry):
            if content.topic.owner_id != user.pk or content.deleted_at is not None:
                raise ValidationError({'content': 'Event content is outside the live owner scope.'})
        elif content.owner_id != user.pk or content.deleted_at is not None:
            raise ValidationError({'content': 'Event content is outside the live owner scope.'})

    if duration_s is not None:
        if kind not in {LearningEvent.STUDY_TIME, LearningEvent.STUDY_SESSION}:
            raise ValidationError({'duration_s': 'Only study events may have a duration.'})
        try:
            duration_s = int(duration_s)
        except (TypeError, ValueError) as exc:
            raise ValidationError({'duration_s': 'Duration must be an integer.'}) from exc
        if duration_s < 0:
            raise ValidationError({'duration_s': 'Duration cannot be negative.'})
        limits = settings.get_many(
            ['analytics.min_session_seconds', 'analytics.max_event_seconds'],
            defaults={
                'analytics.min_session_seconds': 30,
                'analytics.max_event_seconds': 1800,
            },
        )
        minimum = max(0, int(limits['analytics.min_session_seconds']))
        if duration_s < minimum:
            return None, False
        maximum = max(minimum, int(limits['analytics.max_event_seconds']))
        duration_s = min(duration_s, maximum)

    try:
        event_id = UUID(str(event_id)) if event_id is not None else uuid4()
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValidationError({'event_id': 'Event id must be a UUID.'}) from exc

    content_type = ContentType.objects.get_for_model(content) if content is not None else None
    occurred_at = occurred_at or timezone.now()
    event = LearningEvent(
        user=user,
        kind=kind,
        content_type=content_type,
        object_id=content.pk if content is not None else None,
        duration_s=duration_s,
        occurred_at=occurred_at,
        metadata={},
        event_id=event_id,
    )
    event.clean()

    table = connection.ops.quote_name(LearningEvent._meta.db_table)
    columns = ', '.join(connection.ops.quote_name(name) for name in (
        'user_id', 'kind', 'content_type_id', 'object_id', 'duration_s',
        'occurred_at', 'metadata', 'event_id',
    ))
    sql = (
        f'INSERT INTO {table} ({columns}) '
        "VALUES (%s, %s, %s, %s, %s, %s, '{}'::jsonb, %s) "
        'ON CONFLICT ("user_id", "event_id") DO NOTHING '
        'RETURNING "id"'
    )
    with connection.cursor() as cursor:
        cursor.execute(sql, [
            user.pk,
            kind,
            content_type.pk if content_type is not None else None,
            content.pk if content is not None else None,
            duration_s,
            occurred_at,
            event_id,
        ])
        inserted = cursor.fetchone()
    if inserted is not None:
        event.pk = inserted[0]
        return event, True
    return LearningEvent.objects.get(user=user, event_id=event_id), False
