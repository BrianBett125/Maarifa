"""Timezone-aware queue construction and atomic review writes."""

from datetime import datetime, time, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo
from uuid import UUID, NAMESPACE_URL, uuid5

from django.db import transaction
from django.db.models import Q
from django.contrib.auth import get_user_model
from django.utils import timezone

from core.config import settings
from core.preferences import preferences_for
from analytics.events import record_event
from analytics.models import LearningEvent
from .models import Card, ReviewLog, ReviewSession
from .srs import SRS_DEFAULTS, schedule


def config_for(user):
    values = settings.get_many(SRS_DEFAULTS, scope=user, defaults=SRS_DEFAULTS)
    result = dict(SRS_DEFAULTS)
    result.update(values)
    intervals = result['srs.intervals']
    if (not isinstance(intervals, (list, tuple)) or not intervals or len(intervals) > 20
            or any(isinstance(step, bool) or not isinstance(step, int) or not 1 <= step <= 1440 for step in intervals)):
        intervals = SRS_DEFAULTS['srs.intervals']
    result['srs.intervals'] = intervals
    try:
        ease = float(result['srs.starting_ease'])
    except (TypeError, ValueError, OverflowError):
        ease = SRS_DEFAULTS['srs.starting_ease']
    result['srs.starting_ease'] = ease if 1.3 <= ease <= 5 else SRS_DEFAULTS['srs.starting_ease']
    for key, fallback, upper in (
        ('srs.graduating_interval_days', 1, 3650),
        ('srs.max_interval_days', 365, 3650),
        ('srs.daily_new_cards', 20, 500),
        ('srs.daily_review_cap', 200, 2000),
        ('srs.catchup_threshold', 150, 2000),
    ):
        try:
            value = int(result[key])
        except (TypeError, ValueError, OverflowError):
            value = fallback
        minimum = 0 if key == 'srs.daily_new_cards' else 1
        result[key] = fallback if value < minimum else min(upper, value)
    if result['srs.graduating_interval_days'] > result['srs.max_interval_days']:
        result['srs.graduating_interval_days'] = SRS_DEFAULTS['srs.graduating_interval_days']
    try:
        penalty = float(result['srs.lapse_penalty'])
    except (TypeError, ValueError, OverflowError):
        penalty = SRS_DEFAULTS['srs.lapse_penalty']
    result['srs.lapse_penalty'] = penalty if 0 <= penalty <= 1 else SRS_DEFAULTS['srs.lapse_penalty']
    return result


def day_bounds(day, zone):
    tz = ZoneInfo(zone)
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)
    return start.astimezone(dt_timezone.utc), end.astimezone(dt_timezone.utc)


def queue_for(user, *, now=None, config=None, topic_id=None):
    now = now or timezone.now()
    config = config or config_for(user)
    zone = preferences_for(user)['timezone']
    local_day = now.astimezone(ZoneInfo(zone)).date()
    start, end = day_bounds(local_day, zone)
    today_logs = ReviewLog.objects.filter(
        session__owner=user,
        reviewed_at__gte=start,
        reviewed_at__lt=end,
        reviewed_at__lte=now,
        undone_at__isnull=True,
    )
    used = today_logs.count()
    remaining = max(0, int(config['srs.daily_review_cap']) - used)
    if not remaining:
        return [], False
    due_query = Card.objects.filter(deck__owner=user, state__in=[Card.State.LEARNING, Card.State.REVIEW], due_at__lt=end).filter(models_q_buried(local_day))
    fresh_query = Card.objects.filter(deck__owner=user, state=Card.State.NEW).filter(models_q_buried(local_day))
    if topic_id is not None:
        due_query = due_query.filter(deck__topic_id=topic_id)
        fresh_query = fresh_query.filter(deck__topic_id=topic_id)
    due_query = due_query.order_by('due_at', 'pk')
    catch_up = due_query.filter(due_at__lt=start).count() > int(config['srs.catchup_threshold'])
    if catch_up:
        # Grading advances served cards' due_at. The remaining oldest overdue
        # cards therefore form the next day's capped catch-up chunk.
        return list(due_query[:remaining]), True
    due = list(due_query[:remaining])
    new_used = today_logs.filter(state_before=Card.State.NEW).values('card_id').distinct().count()
    new_limit = max(0, int(config['srs.daily_new_cards']) - new_used)
    due = due[:remaining]
    slots = max(0, remaining - len(due))
    fresh = fresh_query.order_by('created_at', 'pk')[:min(slots, new_limit)]
    return due + list(fresh), False


def models_q_buried(day):
    from django.db.models import Q
    return Q(buried_until__isnull=True) | Q(buried_until__lte=day)


@transaction.atomic
def start_session(user, *, topic_id=None):
    get_user_model().objects.select_for_update().get(pk=user.pk)
    active = ReviewSession.objects.filter(owner=user, finished_at__isnull=True).first()
    if active:
        return active
    queue, catch_up = queue_for(user, topic_id=topic_id)
    session = ReviewSession.objects.create(owner=user, catch_up=catch_up, initial_count=len(queue), queue_card_ids=[card.pk for card in queue])
    if not queue:
        session.finished_at = timezone.now()
        session.save(update_fields=['finished_at'])
    return session


def session_card(session):
    done = set(session.logs.filter(undone_at__isnull=True).values_list('card_id', flat=True))
    ids = [pk for pk in session.queue_card_ids if pk not in done]
    cards = {card.pk: card for card in Card.objects.filter(pk__in=ids, deck__owner=session.owner)}
    return next((cards[pk] for pk in ids if pk in cards), None)


@transaction.atomic
def grade_card(*, user, session_id, card_id, grade, token, expected_reps=None, duration_ms=0, now=None):
    token = UUID(str(token))
    session = ReviewSession.objects.select_for_update().get(pk=session_id, owner=user)
    existing = ReviewLog.objects.filter(session=session, token=token).first()
    if existing:
        if existing.card_id != card_id or existing.grade != grade:
            raise ValueError('Submission token was already used for another grade.')
        return existing, False
    if session.finished_at is not None:
        raise ValueError('Review session is finished.')
    card = Card.objects.select_for_update().get(pk=card_id, deck__owner=user)
    if card_id not in session.queue_card_ids:
        raise ValueError('Card is outside this review session.')
    current = session_card(session)
    if current is None or current.pk != card.pk:
        raise ValueError('Card is not the current review item.')
    if expected_reps is not None and int(expected_reps) != card.reps:
        raise ValueError('Card changed in another review tab.')
    if ReviewLog.objects.filter(session=session, card=card, undone_at__isnull=True).exists():
        raise ValueError('Card was already graded in this session.')
    if grade not in ReviewLog.Grade.values:
        raise ValueError('Unknown grade.')
    now = now or timezone.now()
    cfg = config_for(user)
    try:
        duration_ms = int(duration_ms)
    except (TypeError, ValueError, OverflowError):
        duration_ms = 0
    if duration_ms <= 0:
        previous = session.logs.order_by('-reviewed_at', '-pk').values_list('reviewed_at', flat=True).first() or session.started_at
        duration_ms = int((now - previous).total_seconds() * 1000)
    before = {key: getattr(card, key) for key in ('state', 'interval_days', 'ease', 'learning_step', 'lapses', 'reps', 'due_at', 'last_reviewed_at', 'relearning', 'suspended_from_state')}
    policy_state = {'state': 'relearning' if card.relearning else card.state, 'interval_days': card.interval_days, 'ease': card.ease, 'learning_step': card.learning_step, 'lapses': card.lapses, 'relearning': card.relearning}
    result = schedule(grade, policy_state, cfg)
    zone = ZoneInfo(preferences_for(user)['timezone'])
    if result.delay_minutes is not None:
        due_at = now + timedelta(minutes=result.delay_minutes)
    else:
        local_date = now.astimezone(zone).date() + timedelta(days=result.interval_days)
        due_at = datetime.combine(local_date, time.min, tzinfo=zone).astimezone(dt_timezone.utc)
    card.state = result.state
    card.interval_days = result.interval_days
    card.ease = result.ease
    card.learning_step = result.learning_step
    card.relearning = (grade == 'again' and before['state'] == Card.State.REVIEW) or (before['relearning'] and not result.graduated)
    card.lapses = result.lapses
    card.reps += 1
    card.due_at = due_at
    card.last_reviewed_at = now
    card.save(update_fields=['state','interval_days','ease','learning_step','relearning','lapses','reps','due_at','last_reviewed_at','updated_at'])
    log = ReviewLog.objects.create(session=session, card=card, token=token, grade=grade, reviewed_at=now,
        scope_deck_id=card.deck_id, scope_topic_id=card.deck.topic_id,
        interval_before=before['interval_days'] * 86400, interval_after=result.interval_days * 86400 if result.delay_minutes is None else result.delay_minutes * 60,
        ease_before=before['ease'], ease_after=result.ease, state_before=before['state'], state_after=card.state,
        step_before=before['learning_step'], step_after=card.learning_step, lapses_before=before['lapses'], lapses_after=card.lapses,
        reps_before=before['reps'], reps_after=card.reps, due_before=before['due_at'], due_after=card.due_at,
        last_reviewed_before=before['last_reviewed_at'], last_reviewed_after=card.last_reviewed_at,
        relearning_before=before['relearning'], relearning_after=card.relearning,
        suspended_from_before=before['suspended_from_state'], suspended_from_after=card.suspended_from_state,
        duration_ms=max(0,min(duration_ms, 1800000)))
    event_id = uuid5(NAMESPACE_URL, f'maarifa.review:{user.pk}:{session.pk}:{token}')
    record_event(user, LearningEvent.REVIEW_GRADED, event_id=event_id, occurred_at=now)
    if session_card(session) is None:
        session.finished_at = now
        session.save(update_fields=['finished_at'])
    return log, True


@transaction.atomic
def undo_grade(*, user, session_id, token, now=None):
    session = ReviewSession.objects.select_for_update().get(pk=session_id, owner=user)
    log = ReviewLog.objects.select_for_update().get(session=session, token=token)
    if log.undone_at:
        return log, False
    newer = Q(reviewed_at__gt=log.reviewed_at) | Q(reviewed_at=log.reviewed_at, pk__gt=log.pk)
    if ReviewLog.objects.filter(card=log.card, undone_at__isnull=True).filter(newer).exists():
        raise ValueError('A newer grade prevents undo.')
    if session.logs.filter(undone_at__isnull=True).filter(newer).exists():
        raise ValueError('A newer grade prevents undo.')
    card = Card.objects.select_for_update().get(pk=log.card_id, deck__owner=user)
    live = (card.state, card.interval_days, card.ease, card.learning_step, card.lapses, card.reps,
            card.due_at, card.last_reviewed_at, card.relearning, card.suspended_from_state)
    snapshot = (log.state_after, log.interval_after // 86400, log.ease_after, log.step_after,
                log.lapses_after, log.reps_after, log.due_after, log.last_reviewed_after,
                log.relearning_after, log.suspended_from_after)
    if live != snapshot:
        raise ValueError('Card changed since this grade.')
    card.state, card.interval_days, card.ease = log.state_before, log.interval_before // 86400, log.ease_before
    card.learning_step, card.lapses, card.reps, card.due_at = log.step_before, log.lapses_before, log.reps_before, log.due_before
    card.last_reviewed_at = log.last_reviewed_before
    card.relearning = log.relearning_before
    card.suspended_from_state = log.suspended_from_before
    card.save(update_fields=['state','interval_days','ease','learning_step','lapses','reps','due_at','last_reviewed_at','relearning','suspended_from_state','updated_at'])
    log.undone_at = now or timezone.now()
    log.undo_token = UUID(str(token))
    log.save(update_fields=['undone_at','undo_token'])
    session.finished_at = None
    session.save(update_fields=['finished_at'])
    return log, True
