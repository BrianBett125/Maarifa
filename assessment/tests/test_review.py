from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from django.utils import timezone as dj_timezone

from assessment.models import Card, Deck, ReviewLog, ReviewSession
from assessment.review import config_for, day_bounds, grade_card, queue_for, start_session, undo_grade
from analytics.models import LearningEvent

pytestmark = pytest.mark.django_db


def make_card(user, **kwargs):
    deck = Deck.objects.create(owner=user, name='Science')
    return Card.objects.create(deck=deck, front_md='Q', back_md='A', **kwargs)


def test_due_queue_includes_cards_before_local_day_end(user):
    now = datetime(2026, 12, 18, 8, tzinfo=timezone.utc)
    _, end = day_bounds(now.date(), 'UTC')
    card = make_card(user, state=Card.State.REVIEW, interval_days=1,
                     due_at=end - timedelta(seconds=1))
    queue, catchup = queue_for(user, now=now)
    assert [item.pk for item in queue] == [card.pk]
    assert catchup is False


def test_review_queue_can_be_limited_to_one_owned_topic(user, topic):
    from learning_logs.models import Topic

    other_topic = Topic.objects.create(owner=user, text='Other topic')
    first_deck = Deck.objects.create(owner=user, name='Biology', topic=topic)
    other_deck = Deck.objects.create(owner=user, name='Physics', topic=other_topic)
    first = Card.objects.create(
        deck=first_deck, front_md='Q1', back_md='A1', state=Card.State.REVIEW,
        due_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    Card.objects.create(
        deck=other_deck, front_md='Q2', back_md='A2', state=Card.State.REVIEW,
        due_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    queue, _ = queue_for(user, topic_id=topic.pk)
    assert [card.pk for card in queue] == [first.pk]


def test_dst_local_day_is_23_or_25_hours():
    start, end = day_bounds(datetime(2026, 3, 8).date(), 'America/New_York')
    assert (end - start).total_seconds() == 23 * 3600


def test_grade_retry_is_idempotent_and_undo_restores_snapshot(user):
    card = make_card(user)
    session = start_session(user)
    token = uuid4()
    before = (card.state, card.ease, card.interval_days, card.reps, card.due_at)
    log, created = grade_card(user=user, session_id=session.pk, card_id=card.pk,
                              grade='good', token=token, now=session.started_at + timedelta(seconds=5))
    retry, retry_created = grade_card(user=user, session_id=session.pk, card_id=card.pk,
                                      grade='good', token=token)
    assert created and not retry_created and retry.pk == log.pk
    assert log.duration_ms == 5000
    card.refresh_from_db()
    undo_grade(user=user, session_id=session.pk, token=token)
    card.refresh_from_db()
    assert (card.state, card.ease, card.interval_days, card.reps, card.due_at) == before
    assert ReviewLog.objects.filter(session=session).count() == 1
    assert LearningEvent.objects.filter(user=user, kind=LearningEvent.REVIEW_GRADED).count() == 1


def test_grade_rolls_back_card_and_log_when_event_write_fails(user, monkeypatch):
    from assessment import review

    card = make_card(user)
    session = start_session(user)
    before = (card.state, card.interval_days, card.ease, card.learning_step,
              card.lapses, card.reps, card.due_at, card.last_reviewed_at)

    def fail_event(*args, **kwargs):
        raise RuntimeError('event store unavailable')

    monkeypatch.setattr(review, 'record_event', fail_event)
    with pytest.raises(RuntimeError, match='event store unavailable'):
        grade_card(user=user, session_id=session.pk, card_id=card.pk,
                   grade='good', token=uuid4())

    card.refresh_from_db()
    assert (card.state, card.interval_days, card.ease, card.learning_step,
            card.lapses, card.reps, card.due_at, card.last_reviewed_at) == before
    assert not ReviewLog.objects.filter(session=session).exists()


def test_owner_cannot_grade_foreign_card(client, user, other_user):
    card = make_card(other_user)
    session = ReviewSession.objects.create(owner=user)
    with pytest.raises(Card.DoesNotExist):
        grade_card(user=user, session_id=session.pk, card_id=card.pk,
                   grade='good', token=uuid4())


def test_session_rejects_future_card_and_token_reuse_for_other_card(user):
    first = make_card(user)
    second = make_card(user)
    session = start_session(user)
    token = uuid4()
    grade_card(user=user, session_id=session.pk, card_id=first.pk, grade='good', token=token)
    with pytest.raises(ValueError, match='another grade'):
        grade_card(user=user, session_id=session.pk, card_id=second.pk, grade='good', token=token)


def test_undo_refuses_to_overwrite_card_mutation(user):
    card = make_card(user)
    session = start_session(user)
    token = uuid4()
    grade_card(user=user, session_id=session.pk, card_id=card.pk, grade='good', token=token)
    card.refresh_from_db()
    card.ease += Decimal("0.10")
    card.save(update_fields=['ease', 'updated_at'])
    with pytest.raises(ValueError, match='changed since'):
        undo_grade(user=user, session_id=session.pk, token=token)


def test_two_week_break_uses_bounded_oldest_first_catchup(user):
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    deck = Deck.objects.create(owner=user, name='Backlog')
    due = now - timedelta(days=14)
    Card.objects.bulk_create([
        Card(deck=deck, front_md=f'Q{i}', back_md='A', state=Card.State.REVIEW,
             due_at=due + timedelta(seconds=i)) for i in range(400)
    ])
    queue, catch_up = queue_for(user, now=now)
    assert catch_up is True
    assert len(queue) == 200
    assert queue[0].due_at == due


def test_catchup_serves_oldest_chunks_over_following_days(user):
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    deck = Deck.objects.create(owner=user, name='Multi-day backlog')
    due = now - timedelta(days=14)
    cards = Card.objects.bulk_create([
        Card(deck=deck, front_md=f'Q{i}', back_md='A', state=Card.State.REVIEW,
             interval_days=10, due_at=due + timedelta(seconds=i))
        for i in range(5)
    ])
    config = {
        'srs.daily_new_cards': 20,
        'srs.daily_review_cap': 2,
        'srs.catchup_threshold': 1,
    }

    first_queue, catch_up = queue_for(user, now=now, config=config)
    assert catch_up is True
    assert [card.pk for card in first_queue] == [card.pk for card in cards[:2]]

    session = ReviewSession.objects.create(
        owner=user, started_at=now, initial_count=len(first_queue),
        catch_up=True, queue_card_ids=[card.pk for card in first_queue],
    )
    for card in first_queue:
        grade_card(user=user, session_id=session.pk, card_id=card.pk,
                   grade='good', token=uuid4(), now=now)

    next_queue, still_catching_up = queue_for(
        user, now=now + timedelta(days=1), config=config
    )
    assert still_catching_up is True
    assert [card.pk for card in next_queue] == [card.pk for card in cards[2:4]]

    next_session = ReviewSession.objects.create(
        owner=user, started_at=now + timedelta(days=1),
        initial_count=len(next_queue), catch_up=True,
        queue_card_ids=[card.pk for card in next_queue],
    )
    for card in next_queue:
        grade_card(user=user, session_id=next_session.pk, card_id=card.pk,
                   grade='good', token=uuid4(), now=now + timedelta(days=1))

    final_queue, catch_up_finished = queue_for(
        user, now=now + timedelta(days=2), config=config
    )
    assert catch_up_finished is False
    assert [card.pk for card in final_queue] == [cards[4].pk]


def test_future_or_undone_logs_do_not_consume_local_daily_caps(user):
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    cards = [make_card(user), make_card(user)]
    future_session = ReviewSession.objects.create(
        owner=user, started_at=now, finished_at=now
    )
    undone_session = ReviewSession.objects.create(
        owner=user, started_at=now, finished_at=now
    )
    shared = {
        'ease_before': Decimal('2.50'), 'ease_after': Decimal('2.50'),
        'state_before': Card.State.NEW, 'state_after': Card.State.LEARNING,
    }
    ReviewLog.objects.create(
        session=future_session, card=cards[0], token=uuid4(), grade='good',
        reviewed_at=now + timedelta(hours=2), **shared,
    )
    ReviewLog.objects.create(
        session=undone_session, card=cards[1], token=uuid4(), grade='good',
        reviewed_at=now - timedelta(hours=1), undone_at=now, **shared,
    )
    config = {
        'srs.daily_new_cards': 1,
        'srs.daily_review_cap': 1,
        'srs.catchup_threshold': 150,
    }

    queue, catch_up = queue_for(user, now=now, config=config)

    assert catch_up is False
    assert [card.pk for card in queue] == [cards[0].pk]


def test_review_history_prevents_card_deletion(client, user, flashcards_enabled):
    card = make_card(user)
    session = start_session(user)
    grade_card(user=user, session_id=session.pk, card_id=card.pk, grade='good', token=uuid4())
    client.force_login(user)
    response = client.post(f'/flashcards/cards/{card.pk}/delete/')
    assert response.status_code == 302
    assert Card.objects.filter(pk=card.pk).exists()


def test_start_session_resumes_active_session_and_finishes_empty_session(user):
    card = make_card(user)
    active = start_session(user)
    assert start_session(user).pk == active.pk
    ReviewSession.objects.filter(pk=active.pk).update(finished_at=dj_timezone.now())
    Card.objects.filter(pk=card.pk).delete()
    empty = start_session(user)
    assert empty.finished_at is not None
    assert empty.queue_card_ids == []


def test_queue_stops_when_daily_cap_is_exhausted(user):
    make_card(user)
    config = {'srs.daily_review_cap': 0, 'srs.catchup_threshold': 1, 'srs.daily_new_cards': 1}
    assert queue_for(user, config=config) == ([], False)


def test_grade_rejects_finished_stale_and_invalid_submissions(user):
    card = make_card(user)
    session = start_session(user)
    with pytest.raises(ValueError, match='another review tab'):
        grade_card(user=user, session_id=session.pk, card_id=card.pk, grade='good', token=uuid4(), expected_reps=99)
    with pytest.raises(ValueError, match='Unknown grade'):
        grade_card(user=user, session_id=session.pk, card_id=card.pk, grade='skip', token=uuid4())
    ReviewSession.objects.filter(pk=session.pk).update(finished_at=dj_timezone.now())
    with pytest.raises(ValueError, match='finished'):
        grade_card(user=user, session_id=session.pk, card_id=card.pk, grade='good', token=uuid4())


def test_undo_retry_is_idempotent(user):
    card = make_card(user)
    session = start_session(user)
    token = uuid4()
    grade_card(user=user, session_id=session.pk, card_id=card.pk, grade='good', token=token)
    first, changed = undo_grade(user=user, session_id=session.pk, token=token)
    retry, changed_again = undo_grade(user=user, session_id=session.pk, token=token)
    assert changed and not changed_again and retry.pk == first.pk


def test_invalid_operator_srs_settings_fall_back_to_safe_values(user, monkeypatch):
    from assessment import review
    bad = {
        'srs.intervals': {'bad': 'json'}, 'srs.starting_ease': 'nope',
        'srs.graduating_interval_days': 0, 'srs.max_interval_days': 'bad',
        'srs.lapse_penalty': 9, 'srs.daily_new_cards': -1,
        'srs.daily_review_cap': 'oops', 'srs.catchup_threshold': 0,
    }
    monkeypatch.setattr(review.settings, 'get_many', lambda *args, **kwargs: bad)
    config = config_for(user)
    assert config['srs.intervals'] == [1, 10]
    assert config['srs.starting_ease'] == 2.5
    assert config['srs.graduating_interval_days'] == 1
    assert config['srs.max_interval_days'] == 365
    assert config['srs.lapse_penalty'] == 0.2
    assert config['srs.daily_new_cards'] == 20
    assert config['srs.daily_review_cap'] == 200
    assert config['srs.catchup_threshold'] == 150


def test_grade_rejects_cards_outside_snapshot_and_out_of_order(user):
    first = make_card(user)
    second = make_card(user)
    session = start_session(user)
    third = make_card(user)
    with pytest.raises(ValueError, match='outside this review session'):
        grade_card(user=user, session_id=session.pk, card_id=third.pk, grade='good', token=uuid4())
    with pytest.raises(ValueError, match='not the current'):
        grade_card(user=user, session_id=session.pk, card_id=second.pk, grade='good', token=uuid4())
    assert first.pk < second.pk < third.pk


def test_invalid_interval_relationship_and_lapse_value_use_defaults(user, monkeypatch):
    from assessment import review
    values = {
        'srs.intervals': [1, 10], 'srs.starting_ease': 2.5,
        'srs.graduating_interval_days': 500, 'srs.max_interval_days': 100,
        'srs.lapse_penalty': None, 'srs.daily_new_cards': 20,
        'srs.daily_review_cap': 200, 'srs.catchup_threshold': 150,
    }
    monkeypatch.setattr(review.settings, 'get_many', lambda *args, **kwargs: values)
    config = config_for(user)
    assert config['srs.graduating_interval_days'] == 1
    assert config['srs.max_interval_days'] == 100
    assert config['srs.lapse_penalty'] == 0.2


def test_review_summary_counts_hard_as_a_correct_recall(client, user, flashcards_enabled):
    from django.urls import reverse
    card = make_card(user)
    session = start_session(user)
    grade_card(user=user, session_id=session.pk, card_id=card.pk, grade='hard', token=uuid4())
    client.force_login(user)
    response = client.get(reverse('assessment:review_summary', args=[session.pk]))
    assert response.status_code == 200
    assert b'Accuracy: 100%' in response.content
