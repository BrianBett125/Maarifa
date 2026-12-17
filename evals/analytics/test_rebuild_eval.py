"""Golden corpus for timezone-aware, repeatable aggregate rebuilds."""

import json
from datetime import date, datetime
from pathlib import Path

import pytest
from django.contrib.auth.models import User

from core.models import Setting
from core.values import ScopeType, ValueType
from analytics.aggregation import rebuild_aggregates
from analytics.models import DailyAggregate, LearningEvent


CORPUS = Path(__file__).parent / 'corpus' / 'rebuild-and-diff.json'


@pytest.mark.eval
@pytest.mark.django_db
def test_rebuild_matches_the_golden_and_is_idempotent():
    scenario = json.loads(CORPUS.read_text(encoding='utf-8'))
    user = User.objects.create_user(username='eval-analytics-owner', password='pass')
    Setting.objects.create(
        key='ui.timezone',
        scope_type=ScopeType.USER,
        scope_id=user.pk,
        value=scenario['timezone'],
        value_type=ValueType.STR,
        updated_by=user,
    )
    for spec in scenario['events']:
        LearningEvent.objects.create(
            user=user,
            kind=spec['kind'],
            occurred_at=datetime.fromisoformat(spec['occurred_at']),
            duration_s=spec.get('duration_s'),
        )
    DailyAggregate.objects.create(
        user=user, date=date(2026, 12, 1), events=99,
    )

    for _ in range(2):
        rebuild_aggregates(user_ids=[user.pk])
        actual = [
            {
                'date': row.date.isoformat(),
                'minutes': row.minutes,
                'events': row.events,
                'entries_written': row.entries_written,
                'reviews': row.reviews,
            }
            for row in DailyAggregate.objects.filter(user=user).order_by('date')
        ]
        assert actual == scenario['expected']
