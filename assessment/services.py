"""Owner-checked deck and card operations for the flashcards feature."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.config import settings
from learning_logs.models import Entry

from .cloze import parse_cloze
from .models import Card, Deck


class DeckNotEmpty(Exception):
    """A deck must be emptied before it can be deleted."""


class CardLimitReached(Exception):
    """The configured per-deck card limit has been reached."""


def _card_limit():
    try:
        limit = int(settings.get('decks.max_cards_per_deck', default=5000))
    except (TypeError, ValueError):
        limit = 5000
    return max(1, min(limit, 100_000))


def _check_entry_owner(deck, entry):
    if entry is not None and entry.topic.owner_id != deck.owner_id:
        raise ValidationError({'source_entry': _('Choose a note you own.')})
    if entry is not None and (
        entry.deleted_at is not None or entry.topic.deleted_at is not None
    ):
        raise ValidationError(
            {'source_entry': _('Choose a note that is still available.')}
        )


@transaction.atomic
def create_cards(*, deck, kind, front_md, back_md, source_entry=None):
    """Create one basic card or one row per distinct cloze index atomically."""
    locked_deck = Deck.objects.select_for_update().get(pk=deck.pk, owner=deck.owner)
    _check_entry_owner(locked_deck, source_entry)
    definitions = (
        parse_cloze(front_md)
        if kind == Card.Kind.CLOZE
        else [(front_md, back_md)]
    )
    if kind not in Card.Kind.values:
        raise ValidationError({'kind': _('Choose a valid card kind.')})
    if locked_deck.cards.count() + len(definitions) > _card_limit():
        raise CardLimitReached

    return [
        Card.objects.create(
            deck=locked_deck,
            kind=kind,
            front_md=front,
            back_md=back,
            source_entry=source_entry,
        )
        for front, back in definitions
    ]


@transaction.atomic
def delete_empty_deck(*, owner, deck_id):
    deck = Deck.objects.select_for_update().get(pk=deck_id, owner=owner)
    if deck.cards.exists():
        raise DeckNotEmpty
    deck.delete()


def set_suspended(card, suspended):
    if suspended and card.state != Card.State.SUSPENDED:
        card.suspended_from_state = card.state
        card.state = Card.State.SUSPENDED
        card.save(update_fields=['state', 'suspended_from_state', 'updated_at'])
    elif not suspended and card.state == Card.State.SUSPENDED:
        prior = card.suspended_from_state
        if prior not in {Card.State.NEW, Card.State.LEARNING, Card.State.REVIEW}:
            prior = Card.State.NEW
        card.state = prior
        card.suspended_from_state = ''
        card.save(update_fields=['state', 'suspended_from_state', 'updated_at'])
    return card


def bury_card(card, *, today=None):
    card.buried_until = (today or timezone.localdate()) + timedelta(days=1)
    card.save(update_fields=['buried_until', 'updated_at'])
    return card


def owner_entry(owner, entry_id):
    return Entry.objects.select_related('topic').get(
        pk=entry_id, topic__owner=owner, topic__deleted_at__isnull=True
    )

