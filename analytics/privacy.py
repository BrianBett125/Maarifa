"""The only write path allowed to detach or delete analytics records."""

from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from core.audit import record as audit_record
from learning_logs.models import Entry, Topic

from ._privacy_guard import _allow_privacy_mutation
from .models import DailyAggregate, LearningEvent, StudySession


@transaction.atomic
def detach_content(model, object_ids, *, actor=None):
    """Drop links to trashed or purged content while preserving event totals."""
    if model not in {Entry, Topic}:
        raise ValueError('Only learner entries and topics can be detached.')
    object_ids = sorted({int(value) for value in object_ids})
    if not object_ids:
        return 0
    content_type = ContentType.objects.get_for_model(model)
    events = LearningEvent.objects.filter(
        content_type=content_type,
        object_id__in=object_ids,
    )
    count = events.count()
    with _allow_privacy_mutation():
        events.update(content_type=None, object_id=None)
    if count:
        audit_record(
            actor=actor,
            action='analytics.content_detached',
            target='analytics',
            before=None,
            after={'detached_reference_count': count},
        )
    return count


@transaction.atomic
def delete_user_data(user):
    """Remove a user's analytics rows before an account deletion request."""
    event_count = LearningEvent.objects.filter(user=user).count()
    with _allow_privacy_mutation():
        deleted, _ = LearningEvent.objects.filter(user=user).delete()
    aggregates = DailyAggregate.objects.filter(user=user).delete()[0]
    sessions = StudySession.objects.filter(user=user).delete()[0]
    audit_record(
        actor=user,
        action='analytics.user_data_deleted',
        target='analytics',
        before=None,
        after={
            'events': event_count,
            'aggregates': aggregates,
            'sessions': sessions,
        },
    )
    return deleted
