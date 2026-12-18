from datetime import datetime, timezone
from importlib import import_module
from uuid import uuid4

import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.template.loader import render_to_string

from analytics.models import RetentionMetric
from analytics.retention import rebuild_retention, retention_chart_context
from assessment.models import Card, Deck, ReviewLog, ReviewSession
from core.models import ScheduleConfig, Setting
from core.values import ScopeType, ValueType
from learning_logs.models import Topic

pytestmark = pytest.mark.django_db


def _setting(user, key, value, kind):
    Setting.objects.update_or_create(
        key=key, scope_type=ScopeType.USER, scope_id=user.pk,
        defaults={'value': value, 'value_type': kind, 'updated_by': user},
    )


def _log(user, card, *, grade, reviewed_at, undone=False, state_before=Card.State.REVIEW):
    session = ReviewSession.objects.create(owner=user, finished_at=reviewed_at)
    return ReviewLog.objects.create(
        session=session, card=card, token=uuid4(), grade=grade,
        reviewed_at=reviewed_at, ease_before='2.50', ease_after='2.50',
        scope_deck_id=card.deck_id, scope_topic_id=card.deck.topic_id,
        state_before=state_before, state_after=Card.State.REVIEW,
        undone_at=reviewed_at if undone else None,
    )


def test_retention_rebuild_is_repeatable_and_uses_only_live_review_state_logs(user):
    _setting(user, 'ui.timezone', 'Africa/Nairobi', ValueType.STR)
    _setting(user, 'retention.window_days', 3, ValueType.INT)
    topic = Topic.objects.create(owner=user, text='Biology')
    deck = Deck.objects.create(owner=user, name='Cells', topic=topic)
    card = Card.objects.create(deck=deck, front_md='Q', back_md='A', state=Card.State.REVIEW)
    _log(user, card, grade=ReviewLog.Grade.GOOD, reviewed_at=datetime(2026, 12, 14, 10, tzinfo=timezone.utc))
    base = datetime(2026, 12, 17, 10, tzinfo=timezone.utc)
    _log(user, card, grade=ReviewLog.Grade.GOOD, reviewed_at=base)
    _log(user, card, grade=ReviewLog.Grade.EASY, reviewed_at=base)
    _log(user, card, grade=ReviewLog.Grade.HARD, reviewed_at=base)
    _log(user, card, grade=ReviewLog.Grade.AGAIN, reviewed_at=base, undone=True)
    _log(user, card, grade=ReviewLog.Grade.GOOD, reviewed_at=base, undone=True)
    _log(user, card, grade=ReviewLog.Grade.EASY, reviewed_at=base, state_before=Card.State.LEARNING)
    _log(user, card, grade=ReviewLog.Grade.AGAIN, reviewed_at=base)

    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    rebuild_retention(user, now=now)
    first = list(RetentionMetric.objects.filter(user=user).order_by('scope', 'scope_id', 'computed_at').values_list(
        'pk', 'scope', 'scope_id', 'retention', 'sample_count', 'success_count', 'window_days', 'computed_at'
    ))
    rebuild_retention(user, now=now)
    second = list(RetentionMetric.objects.filter(user=user).order_by('scope', 'scope_id', 'computed_at').values_list(
        'pk', 'scope', 'scope_id', 'retention', 'sample_count', 'success_count', 'window_days', 'computed_at'
    ))
    assert first == second
    latest = RetentionMetric.objects.filter(user=user, scope=RetentionMetric.Scope.ALL).latest('computed_at')
    assert (latest.retention, latest.sample_count, latest.success_count) == (pytest.approx(0.5), 4, 2)
    earliest = RetentionMetric.objects.filter(user=user, scope=RetentionMetric.Scope.ALL).earliest('computed_at')
    assert (earliest.retention, earliest.sample_count) == (pytest.approx(1.0), 1)
    assert RetentionMetric.objects.filter(user=user, scope=RetentionMetric.Scope.DECK, scope_id=deck.pk).count() == 3
    assert RetentionMetric.objects.filter(user=user, scope=RetentionMetric.Scope.TOPIC, scope_id=topic.pk).count() == 3


def test_retention_is_owner_scoped_and_empty_history_is_not_zero(user):
    _setting(user, 'retention.window_days', 2, ValueType.INT)
    other_user = User.objects.create_user('retention-other', password='pass-12345')
    other_deck = Deck.objects.create(owner=other_user, name='Private')
    other_card = Card.objects.create(deck=other_deck, front_md='Q', back_md='A', state=Card.State.REVIEW)
    _log(other_user, other_card, grade=ReviewLog.Grade.AGAIN, reviewed_at=datetime(2026, 12, 18, tzinfo=timezone.utc))
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    rebuild_retention(user, now=now)
    metric = RetentionMetric.objects.filter(user=user, scope=RetentionMetric.Scope.ALL).latest('computed_at')
    assert metric.retention is None
    chart = retention_chart_context(user, now=now)
    assert chart['latest'] is None
    assert len(chart['points']) == 2 and all(not point['has_data'] for point in chart['points'])
    assert not RetentionMetric.objects.filter(user=user, scope_id=other_deck.pk).exists()


def test_metric_model_rejects_a_foreign_deck_scope(user):
    other = User.objects.create_user('metric-scope-other', password='pass-12345')
    deck = Deck.objects.create(owner=other, name='Foreign')
    metric = RetentionMetric(
        user=user, scope=RetentionMetric.Scope.DECK, scope_id=deck.pk,
        retention=None, sample_count=0, success_count=0, window_days=30,
        computed_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
    )
    with pytest.raises(ValidationError, match='must belong to the metric owner'):
        metric.full_clean()


def test_retention_config_migration_preserves_custom_settings_and_schedule():
    class HistoricalApps:
        def get_model(self, app_label, model_name):
            return {('core', 'Setting'): Setting, ('core', 'ScheduleConfig'): ScheduleConfig}[
                (app_label, model_name)
            ]

    migration = import_module('analytics.migrations.0006_g35_retention_metrics')
    Setting.objects.filter(
        key='retention.window_days', scope_type=ScopeType.GLOBAL, scope_id=None,
    ).update(value=17, description='custom window')
    ScheduleConfig.objects.filter(name='analytics.retention_compute').update(
        task='operator.tasks.retention', minute='5', hour='3', enabled=True,
        description='custom schedule',
    )
    migration.seed_retention_config(HistoricalApps(), None)
    migration.unseed_retention_config(HistoricalApps(), None)
    setting = Setting.objects.get(key='retention.window_days', scope_type=ScopeType.GLOBAL)
    schedule = ScheduleConfig.objects.get(name='analytics.retention_compute')
    assert (setting.value, setting.description) == (17, 'custom window')
    assert (schedule.task, schedule.enabled, schedule.description) == (
        'operator.tasks.retention', True, 'custom schedule'
    )


def test_review_scope_snapshot_survives_card_move(user):
    _setting(user, 'retention.window_days', 3, ValueType.INT)
    topic = Topic.objects.create(owner=user, text='Original topic')
    original_deck = Deck.objects.create(owner=user, name='Original deck', topic=topic)
    new_topic = Topic.objects.create(owner=user, text='New topic')
    new_deck = Deck.objects.create(owner=user, name='New deck', topic=new_topic)
    card = Card.objects.create(deck=original_deck, front_md='Q', back_md='A')
    _log(user, card, grade=ReviewLog.Grade.GOOD, reviewed_at=datetime(2026, 12, 18, 10, tzinfo=timezone.utc))
    card.deck = new_deck
    card.save(update_fields=['deck', 'updated_at'])
    rebuild_retention(user, now=datetime(2026, 12, 18, 12, tzinfo=timezone.utc))
    assert RetentionMetric.objects.filter(
        user=user, scope=RetentionMetric.Scope.DECK, scope_id=original_deck.pk,
        sample_count=1,
    ).exists()
    assert RetentionMetric.objects.filter(
        user=user, scope=RetentionMetric.Scope.TOPIC, scope_id=topic.pk,
        sample_count=1,
    ).exists()


def test_rebuild_retention_management_command(user):
    from io import StringIO
    output = StringIO()
    call_command('rebuild_retention', stdout=output)
    assert 'Rebuilt' in output.getvalue()


def test_retention_chart_points_include_sample_context(user):
    _setting(user, 'retention.window_days', 2, ValueType.INT)
    deck = Deck.objects.create(owner=user, name='Chemistry')
    card = Card.objects.create(deck=deck, front_md='Q', back_md='A', state=Card.State.REVIEW)
    _log(user, card, grade=ReviewLog.Grade.GOOD, reviewed_at=datetime(2026, 12, 18, 10, tzinfo=timezone.utc))
    rebuild_retention(user, now=datetime(2026, 12, 18, 12, tzinfo=timezone.utc))
    chart = retention_chart_context(user, now=datetime(2026, 12, 18, 12, tzinfo=timezone.utc))
    assert chart['latest']['percent'] == 100
    assert chart['latest']['sample_count'] == 1
    assert chart['line_segments'] == []


def test_retention_chart_keeps_blank_dates_and_breaks_lines_across_gaps(user):
    from decimal import Decimal

    _setting(user, 'retention.window_days', 5, ValueType.INT)
    for day, value, count in ((14, Decimal('1.0000'), 1), (16, Decimal('0.5000'), 2)):
        RetentionMetric.objects.create(
            user=user, scope=RetentionMetric.Scope.ALL, scope_id=None,
            retention=value, sample_count=count, success_count=count,
            window_days=5, computed_at=datetime(2026, 12, day, tzinfo=timezone.utc),
        )
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    context = retention_chart_context(user, now=now)
    assert len(context['points']) == 5
    assert [point['date'].day for point in context['points']] == [14, 15, 16, 17, 18]
    assert [point['has_data'] for point in context['points']] == [True, False, True, False, False]
    assert context['line_segments'] == []
    html = render_to_string('analytics/fragments/_retention_chart.html', context)
    assert 'Dec 14' in html and 'Dec 18' in html
    assert html.count('No data') == 3
    assert '<polyline' not in html


def test_default_retention_chart_covers_the_full_thirty_day_range(user):
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    context = retention_chart_context(user, now=now)
    assert context['window_days'] == 30
    assert len(context['points']) == 30
    assert context['first_date'].isoformat() == '2026-11-19'
    assert context['last_date'].isoformat() == '2026-12-18'
    assert all(not point['has_data'] for point in context['points'])
    assert context['line_segments'] == []
