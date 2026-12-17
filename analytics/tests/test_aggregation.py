from datetime import date, datetime, timezone

import pytest
from django.contrib.auth.models import User
from django.db.models.deletion import ProtectedError
from django.core.management import call_command
from django.core.exceptions import ValidationError
from django.utils.timezone import make_aware

from core.models import Setting
from core.values import ScopeType, ValueType

from analytics.aggregation import aggregate_current_day, aggregate_user_day, rebuild_aggregates
from analytics.events import record_event
from analytics.models import DailyAggregate, LearningEvent, StudySession
from analytics.privacy import delete_user_data, detach_content
from learning_logs.models import Entry, Topic
from learning_logs.trash import soft_delete_entry


pytestmark = pytest.mark.django_db


def set_timezone(user, timezone_name):
    Setting.objects.update_or_create(
        key='ui.timezone',
        scope_type=ScopeType.USER,
        scope_id=user.pk,
        defaults={
            'value': timezone_name,
            'value_type': ValueType.STR,
            'updated_by': user,
        },
    )


def event(user, kind, occurred_at, *, duration_s=None, content=None):
    values = dict(
        user=user,
        kind=kind,
        occurred_at=occurred_at,
        duration_s=duration_s,
    )
    if content is not None:
        return record_event(user, kind, content=content, duration_s=duration_s, occurred_at=occurred_at)[0]
    return LearningEvent.objects.create(**values)


def test_aggregate_groups_by_user_local_date_and_counts_real_activity(user):
    set_timezone(user, 'Africa/Nairobi')
    # 2026-12-16 21:30 UTC is already the next day in Nairobi.
    event(user, LearningEvent.ENTRY_CREATED, datetime(2026, 12, 16, 21, 30, tzinfo=timezone.utc))
    event(user, LearningEvent.ENTRY_EDITED, datetime(2026, 12, 16, 22, 0, tzinfo=timezone.utc))
    event(user, LearningEvent.REVIEW_GRADED, datetime(2026, 12, 16, 22, 10, tzinfo=timezone.utc))
    event(user, LearningEvent.STUDY_TIME, datetime(2026, 12, 16, 22, 20, tzinfo=timezone.utc), duration_s=125)

    aggregate = aggregate_user_day(user, date(2026, 12, 17))

    assert aggregate.events == 4
    assert aggregate.entries_written == 2
    assert aggregate.reviews == 1
    assert aggregate.minutes == 2


def test_aggregate_rejects_non_date_inputs(user):
    with pytest.raises(TypeError, match='day must be a date'):
        aggregate_user_day(user, '2026-12-17')


def test_aggregate_respects_dst_local_day_bounds(user):
    set_timezone(user, 'America/New_York')
    event(user, LearningEvent.SEARCH_RUN, datetime(2026, 3, 8, 4, 59, 59, tzinfo=timezone.utc))
    event(user, LearningEvent.SEARCH_RUN, datetime(2026, 3, 8, 5, 0, tzinfo=timezone.utc))
    event(user, LearningEvent.SEARCH_RUN, datetime(2026, 3, 9, 3, 59, 59, tzinfo=timezone.utc))
    event(user, LearningEvent.SEARCH_RUN, datetime(2026, 3, 9, 4, 0, tzinfo=timezone.utc))

    aggregate = aggregate_user_day(user, date(2026, 3, 8))

    assert aggregate.events == 2


def test_rebuild_is_repeatable_and_removes_stale_rows(user):
    event(user, LearningEvent.ENTRY_CREATED, datetime(2026, 12, 15, tzinfo=timezone.utc))
    stale = DailyAggregate.objects.create(user=user, date=date(2026, 12, 10), events=99)

    assert rebuild_aggregates(user_ids=[user.pk]) == 1
    first = list(DailyAggregate.objects.filter(user=user).values_list(
        'date', 'minutes', 'events', 'entries_written', 'reviews'
    ))
    assert first == [(date(2026, 12, 15), 0, 1, 1, 0)]
    assert rebuild_aggregates(user_ids=[user.pk]) == 1
    second = list(DailyAggregate.objects.filter(user=user).values_list(
        'date', 'minutes', 'events', 'entries_written', 'reviews'
    ))
    assert second == first
    assert not DailyAggregate.objects.filter(pk=stale.pk).exists()


def test_current_day_uses_the_users_timezone(user):
    set_timezone(user, 'Africa/Nairobi')
    aggregate = aggregate_current_day(
        user,
        now=datetime(2026, 12, 16, 22, 0, tzinfo=timezone.utc),
    )
    assert aggregate.date == date(2026, 12, 17)
    assert aggregate.events == 0
    assert not DailyAggregate.objects.filter(user=user, date=aggregate.date).exists()


def test_rebuild_command_prints_the_row_count(user):
    event(user, LearningEvent.SEARCH_RUN, datetime(2026, 12, 16, tzinfo=timezone.utc))
    from io import StringIO

    output = StringIO()
    call_command('rebuild_aggregates', stdout=output)
    assert 'Rebuilt 1 daily aggregate rows.' in output.getvalue()


def test_rebuild_command_surfaces_invalid_scope_errors(monkeypatch):
    from django.core.management import call_command
    from django.core.management.base import CommandError

    def fail_rebuild(**_kwargs):
        raise ValueError('invalid rebuild scope')

    monkeypatch.setattr(
        'analytics.management.commands.rebuild_aggregates.rebuild_aggregates',
        fail_rebuild,
    )
    with pytest.raises(CommandError, match='invalid rebuild scope'):
        call_command('rebuild_aggregates')


def test_rebuild_range_replaces_only_selected_days(user):
    event(user, LearningEvent.SEARCH_RUN, datetime(2026, 12, 14, tzinfo=timezone.utc))
    event(user, LearningEvent.ENTRY_CREATED, datetime(2026, 12, 15, tzinfo=timezone.utc))
    event(user, LearningEvent.REVIEW_GRADED, datetime(2026, 12, 16, tzinfo=timezone.utc))
    before = DailyAggregate.objects.create(user=user, date=date(2026, 12, 14), events=8)
    selected = DailyAggregate.objects.create(user=user, date=date(2026, 12, 15), events=9)
    after = DailyAggregate.objects.create(user=user, date=date(2026, 12, 16), events=10)

    assert rebuild_aggregates(
        user_ids=[user.pk], start_date=date(2026, 12, 15), end_date=date(2026, 12, 15)
    ) == 1
    before.refresh_from_db()
    after.refresh_from_db()
    assert (before.events, after.events) == (8, 10)
    assert not DailyAggregate.objects.filter(pk=selected.pk).exists()
    assert DailyAggregate.objects.get(user=user, date=date(2026, 12, 15)).entries_written == 1


def test_rollup_task_rebuilds_from_all_users(user):
    event(user, LearningEvent.SEARCH_RUN, datetime(2026, 12, 16, tzinfo=timezone.utc))
    from analytics.tasks import rollup_daily_aggregates

    assert rollup_daily_aggregates.run() == 1


def test_privacy_service_detaches_content_and_preserves_counts(user):
    topic = Topic.objects.create(owner=user, text='Topic')
    entry = Entry.objects.create(topic=topic, body_markdown='Note')
    opened, _ = record_event(
        user,
        LearningEvent.ENTRY_OPENED,
        content=entry,
    )

    assert detach_content(Entry, [entry.pk], actor=user) == 1
    opened.refresh_from_db()
    assert opened.content_type_id is None
    assert opened.object_id is None
    assert LearningEvent.objects.filter(user=user).count() == 1


def test_trashing_content_detaches_events_without_erasing_activity(user):
    topic = Topic.objects.create(owner=user, text='Topic')
    entry = Entry.objects.create(topic=topic, body_markdown='Note')
    opened, _ = record_event(user, LearningEvent.ENTRY_OPENED, content=entry)

    soft_delete_entry(entry, user)

    opened.refresh_from_db()
    assert opened.content_type_id is None
    assert opened.object_id is None
    aggregate = aggregate_user_day(user, opened.occurred_at.date())
    assert aggregate.events == 1


def test_user_deletion_requires_privacy_service(user):
    LearningEvent.objects.create(user=user, kind=LearningEvent.SEARCH_RUN)
    DailyAggregate.objects.create(user=user, date=date(2026, 12, 16), events=1)
    StudySession.objects.create(user=user)

    with pytest.raises(ProtectedError):
        user.delete()
    delete_user_data(user)
    user.delete()
    assert not User.objects.filter(pk=user.pk).exists()


def test_detach_rejects_untracked_models_and_empty_object_lists(user):
    with pytest.raises(ValueError, match='Only learner entries and topics'):
        detach_content(StudySession, [1], actor=user)
    assert detach_content(Entry, [], actor=user) == 0


def test_study_session_rejects_end_before_start(user):
    session = StudySession(
        user=user,
        started_at=make_aware(datetime(2026, 12, 17, 10, 0)),
        ended_at=make_aware(datetime(2026, 12, 17, 9, 0)),
    )
    with pytest.raises(ValidationError, match='cannot end before'):
        session.full_clean()
