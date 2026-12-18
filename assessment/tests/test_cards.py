from datetime import date

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from assessment.cloze import ClozeSyntaxError
from assessment.models import Card, Deck
from assessment.services import (
    CardLimitReached,
    DeckNotEmpty,
    bury_card,
    create_cards,
    delete_empty_deck,
    _card_limit,
    set_suspended,
    owner_entry,
)
from core.models import FeatureFlag, Setting
from core.values import ScopeType, ValueType
from learning_logs.models import Entry, Topic
from learning_logs.trash import soft_delete_entry

pytestmark = pytest.mark.django_db


def test_basic_card_rendering_sanitizes_html_and_urls(user):
    deck = Deck.objects.create(owner=user, name='Biology')
    card = Card.objects.create(
        deck=deck,
        front_md='<script>alert(1)</script> What is **ATP**?\n\n[x](javascript:alert(1))',
        back_md='<img src=x onerror=alert(1)>Energy currency.',
    )

    assert 'script' not in card.front_html.lower()
    assert 'javascript:' not in card.front_html.lower()
    assert '<img' not in card.back_html.lower()
    assert 'Energy currency.' in card.back_html


def test_create_cloze_cards_groups_repeated_indices_and_checks_owner(user, topic, entry):
    deck = Deck.objects.create(owner=user, name='Biology', topic=topic)
    cards = create_cards(
        deck=deck,
        kind=Card.Kind.CLOZE,
        front_md='{{c2::cellulose}} protects {{c1::plant cells}} and {{c1::leaves}}.',
        back_md='',
        source_entry=entry,
    )

    assert len(cards) == 2
    assert cards[0].front_md == 'cellulose protects […] and […].'
    assert cards[1].front_md == '[…] protects plant cells and leaves.'
    assert cards[0].back_md == 'cellulose protects plant cells and leaves.'
    assert all(card.source_entry_id == entry.pk for card in cards)


def test_create_cloze_rejects_malformed_syntax_and_cross_owner_entry(
    user, other_user
):
    deck = Deck.objects.create(owner=user, name='Private deck')
    foreign_topic = Topic.objects.create(owner=other_user, text='Private topic')
    foreign_entry = Entry.objects.create(
        topic=foreign_topic, body_markdown='Private note.'
    )
    with pytest.raises(ClozeSyntaxError):
        create_cards(
            deck=deck,
            kind=Card.Kind.CLOZE,
            front_md='{{c1::broken',
            back_md='',
        )
    with pytest.raises(ValidationError, match='note you own'):
        create_cards(
            deck=deck,
            kind=Card.Kind.BASIC,
            front_md='Question',
            back_md='Answer',
            source_entry=foreign_entry,
        )


def test_card_cap_is_enforced_for_generated_cloze_rows(user):
    deck = Deck.objects.create(owner=user, name='Capped')
    Setting.objects.update_or_create(
        key='decks.max_cards_per_deck',
        scope_type=ScopeType.GLOBAL,
        scope_id=None,
        defaults={'value': 2, 'value_type': ValueType.INT},
    )
    create_cards(
        deck=deck,
        kind=Card.Kind.BASIC,
        front_md='Question',
        back_md='Answer',
    )
    with pytest.raises(CardLimitReached):
        create_cards(
            deck=deck,
            kind=Card.Kind.CLOZE,
            front_md='{{c1::one}} and {{c2::two}}',
            back_md='',
        )
    assert deck.cards.count() == 1


def test_daily_review_settings_are_seeded_but_not_applied_during_creation(user):
    deck = Deck.objects.create(owner=user, name='Daily limits')
    assert Setting.objects.get(key='decks.max_cards_per_deck').value == 5000
    assert Setting.objects.get(key='srs.daily_new_cards').value == 20
    assert Setting.objects.get(key='srs.daily_review_cap').value == 200
    assert FeatureFlag.objects.get(key='flashcards').enabled is False
    Setting.objects.update_or_create(
        key='srs.daily_new_cards',
        scope_type=ScopeType.GLOBAL,
        scope_id=None,
        defaults={'value': 1, 'value_type': ValueType.INT},
    )

    created = create_cards(
        deck=deck,
        kind=Card.Kind.BASIC,
        front_md='Question one',
        back_md='Answer one',
    ) + create_cards(
        deck=deck,
        kind=Card.Kind.BASIC,
        front_md='Question two',
        back_md='Answer two',
    )

    assert len(created) == 2


def test_source_entry_soft_trash_is_unavailable_but_hard_purge_nulls_link(
    user, entry
):
    deck = Deck.objects.create(owner=user, name='Study')
    card = Card.objects.create(
        deck=deck,
        front_md='Question',
        back_md='Answer',
        source_entry=entry,
    )
    soft_delete_entry(entry, user)
    card.refresh_from_db()
    assert card.source_entry_id == entry.pk
    assert card.source_entry.deleted_at is not None

    entry_id = entry.pk
    from learning_logs.models import Entry

    Entry.all_objects.filter(pk=entry_id).delete()
    card.refresh_from_db()
    assert card.source_entry_id is None


def test_suspend_resume_bury_and_empty_deck_delete(user):
    deck = Deck.objects.create(owner=user, name='Study')
    card = Card.objects.create(
        deck=deck,
        front_md='Question',
        back_md='Answer',
        state=Card.State.REVIEW,
    )
    set_suspended(card, True)
    assert card.state == Card.State.SUSPENDED
    set_suspended(card, False)
    assert card.state == Card.State.REVIEW
    bury_card(card, today=date(2026, 12, 18))
    assert card.buried_until == date(2026, 12, 19)
    with pytest.raises(DeckNotEmpty):
        delete_empty_deck(owner=user, deck_id=deck.pk)
    card.delete()
    delete_empty_deck(owner=user, deck_id=deck.pk)
    assert not Deck.objects.filter(pk=deck.pk).exists()


def test_service_fallbacks_invalid_kind_and_unavailable_source(user, entry):
    from unittest.mock import patch

    from core.config import settings as app_settings

    deck = Deck.objects.create(owner=user, name='Fallbacks')
    with patch.object(app_settings, 'get', side_effect=ValueError):
        assert _card_limit() == 5000
    with pytest.raises(ValidationError, match='valid card kind'):
        create_cards(deck=deck, kind='unknown', front_md='Q', back_md='A')

    assert owner_entry(user, entry.pk).pk == entry.pk
    entry.deleted_at = timezone.now()
    entry.save(update_fields=['deleted_at'])
    with pytest.raises(ValidationError, match='still available'):
        create_cards(deck=deck, kind=Card.Kind.BASIC, front_md='Q', back_md='A', source_entry=entry)
    entry.refresh_from_db()
    with pytest.raises(Entry.DoesNotExist):
        owner_entry(user, 999999)


def test_resume_with_invalid_saved_state_falls_back_to_new(user):
    deck = Deck.objects.create(owner=user, name='Suspension')
    card = Card.objects.create(
        deck=deck,
        front_md='Question',
        back_md='Answer',
        state=Card.State.SUSPENDED,
        suspended_from_state='unexpected',
    )
    set_suspended(card, False)
    assert card.state == Card.State.NEW


def test_card_string_and_partial_save_keep_cached_html(user):
    deck = Deck.objects.create(owner=user, name='Cached')
    card = Card.objects.create(deck=deck, front_md='Question', back_md='Answer')
    assert str(card) == 'Cached: Question'
    card.state = Card.State.REVIEW
    card.save(update_fields=['state', 'updated_at'])
    card.refresh_from_db()
    assert card.front_html == '<p>Question</p>'
    card.front_md = 'Changed'
    card.save(update_fields=['front_md'])
    card.refresh_from_db()
    assert card.front_html == '<p>Changed</p>'

