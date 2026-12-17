from uuid import uuid4

import pytest
from django.core.exceptions import ValidationError

from core.models import Setting
from core.values import ScopeType, ValueType
from learning_logs.models import Entry, Topic

from analytics.events import record_event
from analytics.models import LearningEvent


pytestmark = pytest.mark.django_db


def set_setting(key, value, *, user=None, value_type=ValueType.INT):
    scope_type = ScopeType.USER if user is not None else ScopeType.GLOBAL
    scope_id = user.pk if user is not None else None
    Setting.objects.update_or_create(
        key=key,
        scope_type=scope_type,
        scope_id=scope_id,
        defaults={'value': value, 'value_type': value_type},
    )


def test_record_event_is_idempotent_and_keeps_metadata_empty(user):
    topic = Topic.objects.create(owner=user, text='Private topic')
    entry = Entry.objects.create(topic=topic, body_markdown='Private note text')
    event_id = uuid4()

    first, created_first = record_event(
        user, LearningEvent.ENTRY_OPENED, content=entry, event_id=event_id
    )
    second, created_second = record_event(
        user, LearningEvent.ENTRY_OPENED, content=entry, event_id=event_id
    )

    assert created_first is True
    assert created_second is False
    assert second.pk == first.pk
    assert first.content_object == entry
    assert first.metadata == {}
    assert 'Private note text' not in str(first.metadata)


def test_disabled_tracking_stops_event_writes(user):
    set_setting('analytics.enabled', False, user=user, value_type=ValueType.BOOL)

    event, created = record_event(user, LearningEvent.SEARCH_RUN)

    assert event is None
    assert created is False
    assert not LearningEvent.objects.filter(user=user).exists()


def test_event_rejects_non_owned_or_unsupported_content(user):
    from django.contrib.auth.models import User

    other = User.objects.create_user(username='other-analytics', password='pass-12345')
    topic = Topic.objects.create(owner=other, text='Other topic')
    entry = Entry.objects.create(topic=topic, body_markdown='Other note')

    with pytest.raises(ValidationError, match='outside the live owner scope'):
        record_event(user, LearningEvent.ENTRY_OPENED, content=entry)
    with pytest.raises(ValidationError, match='Unsupported learning event kind'):
        record_event(user, 'entry.read')
    with pytest.raises(ValidationError, match='Unsupported event content type'):
        record_event(user, LearningEvent.ENTRY_OPENED, content=user)


def test_event_rejects_foreign_topic_and_malformed_identifiers(user):
    from django.contrib.auth.models import User

    set_setting('analytics.enabled', True, user=user, value_type=ValueType.BOOL)
    other = User.objects.create_user(username='other-topic-analytics', password='pass-12345')
    topic = Topic.objects.create(owner=other, text='Other topic')
    assert topic.owner_id != user.pk
    with pytest.raises(ValidationError, match='outside the live owner scope'):
        record_event(user, LearningEvent.ENTRY_OPENED, content=topic)
    with pytest.raises(ValidationError, match='Duration must be an integer'):
        record_event(user, LearningEvent.STUDY_TIME, duration_s='not-seconds')
    with pytest.raises(ValidationError, match='Event id must be a UUID'):
        record_event(user, LearningEvent.SEARCH_RUN, event_id='invalid-id')


def test_study_duration_is_minimum_checked_and_server_clamped(user):
    event, created = record_event(
        user, LearningEvent.STUDY_TIME, duration_s=29, event_id=uuid4()
    )
    assert (event, created) == (None, False)

    event, created = record_event(
        user, LearningEvent.STUDY_TIME, duration_s=5000, event_id=uuid4()
    )
    assert created is True
    assert event.duration_s == 1800

    with pytest.raises(ValidationError, match='cannot be negative'):
        record_event(user, LearningEvent.STUDY_TIME, duration_s=-1)
    with pytest.raises(ValidationError, match='Only study events'):
        record_event(user, LearningEvent.SEARCH_RUN, duration_s=60)


def test_learning_events_block_regular_mutations(user):
    event, _ = record_event(user, LearningEvent.SEARCH_RUN)

    event.metadata = {'query': 'private words'}
    with pytest.raises(ValidationError, match='append-only'):
        event.save()
    with pytest.raises(ValidationError, match='append-only'):
        LearningEvent.objects.filter(pk=event.pk).update(kind=LearningEvent.ENTRY_OPENED)
    with pytest.raises(ValidationError, match='privacy service'):
        LearningEvent.objects.filter(pk=event.pk).delete()
    with pytest.raises(ValidationError, match='privacy service'):
        event.delete()


def test_model_rejects_invalid_kind_content_and_duration(user):
    for changes, message in (
        ({'kind': 'unknown.action'}, 'Unsupported learning event kind'),
        ({'metadata': {'search': 'private'}}, 'metadata must not contain learner content'),
        ({'duration_s': 60}, 'Only study events may have a duration'),
    ):
        values = {'kind': LearningEvent.SEARCH_RUN, **changes}
        event = LearningEvent(user=user, **values)
        with pytest.raises(ValidationError, match=message):
            event.clean()
