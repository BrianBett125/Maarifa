import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from analytics.models import RetentionMetric
from analytics.retention import rebuild_retention
from assessment.models import Card, Deck, ReviewLog, ReviewSession
from core.models import Setting
from core.values import ScopeType, ValueType

pytestmark = [pytest.mark.django_db, pytest.mark.eval]


@pytest.fixture
def user(db, django_user_model):
    return django_user_model.objects.create_user(username='retention-eval-owner')


def test_retention_rebuild_matches_frozen_corpus_and_is_byte_stable(user):
    corpus_path = Path(__file__).parent / 'corpus' / 'rebuild-diff.json'
    corpus = json.loads(corpus_path.read_text())
    Setting.objects.update_or_create(
        key='retention.window_days', scope_type=ScopeType.USER, scope_id=user.pk,
        defaults={'value': corpus['window_days'], 'value_type': ValueType.INT, 'updated_by': user},
    )
    deck = Deck.objects.create(owner=user, name='Eval deck')
    card = Card.objects.create(deck=deck, front_md='Prompt', back_md='Answer')
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    for item in corpus['reviews']:
        reviewed_at = now - timedelta(days=item['days_ago'])
        session = ReviewSession.objects.create(owner=user, finished_at=reviewed_at)
        ReviewLog.objects.create(
            session=session, card=card, token=uuid4(), grade=item['grade'],
            reviewed_at=reviewed_at, ease_before='2.50', ease_after='2.50',
            state_before=item['state_before'], state_after='review',
            undone_at=reviewed_at if item['undone'] else None,
        )

    rebuild_retention(user, now=now)
    first = list(RetentionMetric.objects.filter(user=user).order_by('scope', 'scope_id', 'computed_at').values_list(
        'pk', 'scope', 'scope_id', 'retention', 'sample_count', 'success_count', 'window_days', 'computed_at'
    ))
    rebuild_retention(user, now=now)
    second = list(RetentionMetric.objects.filter(user=user).order_by('scope', 'scope_id', 'computed_at').values_list(
        'pk', 'scope', 'scope_id', 'retention', 'sample_count', 'success_count', 'window_days', 'computed_at'
    ))
    metric = RetentionMetric.objects.filter(user=user, scope=RetentionMetric.Scope.ALL).latest('computed_at')
    assert first == second
    assert str(metric.retention) == corpus['expected']['retention']
    assert metric.success_count == corpus['expected']['success_count']
    assert metric.sample_count == corpus['expected']['sample_count']
