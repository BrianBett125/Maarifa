from datetime import date, datetime, timezone
from uuid import uuid4

import pytest
from django.contrib.auth.models import User

from assessment.models import Card, Deck, ReviewLog, ReviewSession
from core.models import Setting
from core.values import ScopeType, ValueType
from notifications.models import NotificationAddress, ReminderDelivery
from notifications.tasks import (
    deliver_due_review_reminder,
    due_review_reminder_eligible,
    sweep_due_reviews,
)

pytestmark = pytest.mark.django_db


def _setting(user, key, value, kind):
    Setting.objects.update_or_create(
        key=key, scope_type=ScopeType.USER, scope_id=user.pk,
        defaults={'value': value, 'value_type': kind, 'updated_by': user},
    )


def _user(name='revision-owner'):
    user = User.objects.create_user(name, email=f'{name}@example.test', password='pass-12345')
    _setting(user, 'ui.timezone', 'America/New_York', ValueType.STR)
    _setting(user, 'notifications.email_enabled', True, ValueType.BOOL)
    _setting(user, 'notifications.reminder_time', '19:00', ValueType.STR)
    _setting(user, 'notifications.quiet_hours', {'start': '21:00', 'end': '07:00'}, ValueType.JSON)
    _setting(user, 'reminders.min_due', 10, ValueType.INT)
    NotificationAddress.objects.create(
        user=user, email=user.email, verified_at=datetime(2026, 1, 1, tzinfo=timezone.utc)
    )
    return user


def _cards(user, count):
    deck = Deck.objects.create(owner=user, name='Calculus')
    return [Card.objects.create(
        deck=deck, front_md=f'Q{i}', back_md='A', state=Card.State.REVIEW,
        due_at=datetime(2026, 3, 8, 20, tzinfo=timezone.utc),
    ) for i in range(count)]


def test_due_review_reminder_is_dst_safe_and_checks_threshold():
    owner = _user()
    _cards(owner, 9)
    now = datetime(2026, 3, 8, 23, 5, tzinfo=timezone.utc)  # 19:05 after spring DST jump.
    assert due_review_reminder_eligible(owner, now=now) is None
    _cards(owner, 1)
    eligible = due_review_reminder_eligible(owner, now=now)
    assert eligible['due_count'] == 10
    assert eligible['local_date'] == date(2026, 3, 8)
    assert eligible['deck_title'] == 'Calculus'


def test_reminder_requires_opt_in_and_suppresses_quiet_hours():
    owner = _user('quiet-owner')
    _cards(owner, 10)
    _setting(owner, 'notifications.email_enabled', False, ValueType.BOOL)
    assert due_review_reminder_eligible(owner, now=datetime(2026, 3, 8, 23, 5, tzinfo=timezone.utc)) is None
    _setting(owner, 'notifications.email_enabled', True, ValueType.BOOL)
    _setting(owner, 'notifications.reminder_time', '21:00', ValueType.STR)
    assert due_review_reminder_eligible(owner, now=datetime(2026, 3, 9, 1, 5, tzinfo=timezone.utc)) is None


def test_review_today_suppresses_reminder_across_dst_local_day():
    owner = _user('reviewed-owner')
    cards = _cards(owner, 10)
    session = ReviewSession.objects.create(owner=owner)
    ReviewLog.objects.create(
        session=session, card=cards[0], token=uuid4(), grade=ReviewLog.Grade.GOOD,
        reviewed_at=datetime(2026, 3, 8, 22, 59, tzinfo=timezone.utc),
        ease_before='2.50', ease_after='2.50', state_before=Card.State.REVIEW,
        state_after=Card.State.REVIEW,
    )
    assert due_review_reminder_eligible(
        owner, now=datetime(2026, 3, 8, 23, 5, tzinfo=timezone.utc)
    ) is None


def test_review_undo_does_not_restore_same_day_reminder_eligibility():
    owner = _user('undone-owner')
    card = _cards(owner, 10)[0]
    reviewed_at = datetime(2026, 3, 8, 22, 59, tzinfo=timezone.utc)
    session = ReviewSession.objects.create(owner=owner, finished_at=reviewed_at)
    ReviewLog.objects.create(
        session=session, card=card, token=uuid4(), grade=ReviewLog.Grade.GOOD,
        reviewed_at=reviewed_at, undone_at=datetime(2026, 3, 8, 23, 0, tzinfo=timezone.utc),
        ease_before='2.50', ease_after='2.50', state_before=Card.State.REVIEW,
        state_after=Card.State.REVIEW,
    )
    assert due_review_reminder_eligible(
        owner, now=datetime(2026, 3, 8, 23, 5, tzinfo=timezone.utc)
    ) is None


def test_local_midnight_before_dst_transition_is_not_counted_as_today():
    owner = _user('midnight-owner')
    card = _cards(owner, 10)[0]
    reviewed_at = datetime(2026, 3, 8, 4, 59, tzinfo=timezone.utc)  # 23:59 on Mar 7 locally.
    session = ReviewSession.objects.create(owner=owner, finished_at=reviewed_at)
    ReviewLog.objects.create(
        session=session, card=card, token=uuid4(), grade=ReviewLog.Grade.GOOD,
        reviewed_at=reviewed_at, ease_before='2.50', ease_after='2.50',
        state_before=Card.State.REVIEW, state_after=Card.State.REVIEW,
    )
    eligible = due_review_reminder_eligible(
        owner, now=datetime(2026, 3, 8, 23, 5, tzinfo=timezone.utc)
    )
    assert eligible is not None
    assert eligible['local_date'] == date(2026, 3, 8)


def test_changed_or_bounced_notification_address_suppresses_revision_reminder():
    owner = _user('address-owner')
    _cards(owner, 10)
    address = NotificationAddress.objects.get(user=owner)
    address.email = 'stale@example.test'
    address.save(update_fields=['email', 'updated_at'])
    now = datetime(2026, 3, 8, 23, 5, tzinfo=timezone.utc)
    assert due_review_reminder_eligible(owner, now=now) is None
    address.email = owner.email
    address.verified_at = None
    address.save(update_fields=['email', 'verified_at', 'updated_at'])
    assert due_review_reminder_eligible(owner, now=now) is None
    address.verified_at = now
    address.bounced_at = now
    address.save(update_fields=['email', 'bounced_at', 'updated_at'])
    assert due_review_reminder_eligible(owner, now=now) is None


def test_opt_out_after_queue_prevents_delivery(monkeypatch):
    owner = _user('optout-owner')
    _cards(owner, 10)
    local_day = date(2026, 3, 8)
    delivery = ReminderDelivery.objects.create(
        user=owner, local_date=local_day, kind='revision.reminder'
    )
    now = datetime(2026, 3, 8, 23, 5, tzinfo=timezone.utc)
    _setting(owner, 'notifications.email_enabled', False, ValueType.BOOL)
    monkeypatch.setattr('notifications.tasks.timezone.now', lambda: now)
    monkeypatch.setattr('notifications.tasks.deliver', lambda **_kw: pytest.fail('must not send'))
    assert deliver_due_review_reminder.run(delivery.pk) is False
    delivery.refresh_from_db()
    assert delivery.status == ReminderDelivery.FAILED
    assert delivery.failure_code == 'no_longer_eligible'


def test_daily_revision_delivery_claim_is_idempotent(monkeypatch, django_capture_on_commit_callbacks):
    owner = _user('delivery-owner')
    _cards(owner, 10)
    queued = []
    monkeypatch.setattr('notifications.tasks.deliver_due_review_reminder.delay', queued.append)
    now = datetime(2026, 3, 8, 23, 5, tzinfo=timezone.utc)
    monkeypatch.setattr('notifications.tasks.timezone.now', lambda: now)
    with django_capture_on_commit_callbacks(execute=True):
        assert sweep_due_reviews.run() == 1
        assert sweep_due_reviews.run() == 1  # re-enqueues the pending claim; send claim remains single-use.
    assert len(queued) == 2
    delivery = ReminderDelivery.objects.get(user=owner, kind='revision.reminder')
    sends = []
    monkeypatch.setattr('notifications.tasks.deliver', lambda **kw: (sends.append(kw), 'provider-1')[1])
    monkeypatch.setenv('PUBLIC_BASE_URL', 'https://example.test')
    monkeypatch.setattr('notifications.tasks.timezone.now', lambda: now)
    assert deliver_due_review_reminder.run(delivery.pk) is True
    assert deliver_due_review_reminder.run(delivery.pk) is False
    delivery.refresh_from_db()
    assert delivery.status == ReminderDelivery.SENT
    assert len(sends) == 1
    assert sends[0]['idempotency_key'] == f'{owner.pk}:2026-03-08:revision.reminder'
    assert 'Start reviewing: https://example.test/flashcards/review/' in sends[0]['text']
    assert 'Unsubscribe from study reminders: https://example.test/notifications/unsubscribe/' in sends[0]['text']
