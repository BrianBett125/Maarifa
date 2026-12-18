"""Learner-reviewed AI flashcard proposals."""

import hashlib

from django.core.exceptions import ValidationError
from django.db import transaction

from services.llm import gateway
from learning_logs.models import Entry

from .models import Card, CardProposal, Deck
from .services import create_cards


def propose_cards(*, owner, entry, count=5):
    if entry.topic.owner_id != owner.pk or entry.deleted_at or entry.topic.deleted_at:
        raise ValidationError('Choose a live note you own.')
    try:
        count = int(count)
    except (ValueError, TypeError):
        raise ValidationError('Choose between 1 and 20 cards.')
    if not 1 <= count <= 20:
        raise ValidationError('Choose between 1 and 20 cards.')
    source = f'{entry.display_title}\n\n{entry.body_markdown}'[:12000]
    source_hash = hashlib.sha256(source.encode('utf-8')).hexdigest()
    result = gateway.call(owner, 'cards', {'source': source, 'count': count})
    if not result.get('ok'):
        raise ValidationError(result.get('error', {}).get('message', 'AI is unavailable, try again.'))
    rows = result['result']['cards']
    if not rows or len(rows) > count:
        raise ValidationError('The generated card list was invalid. Try again.')
    try:
        current_entry = Entry.objects.select_related('topic').get(
            pk=entry.pk, topic__owner=owner, deleted_at__isnull=True,
            topic__deleted_at__isnull=True,
        )
    except Entry.DoesNotExist as exc:
        raise ValidationError('The source note is no longer available.') from exc
    current_source = f'{current_entry.display_title}\n\n{current_entry.body_markdown}'[:12000]
    if hashlib.sha256(current_source.encode('utf-8')).hexdigest() != source_hash:
        raise ValidationError('The source note changed during generation. Try again.')
    return [CardProposal.objects.create(
        owner=owner, entry=current_entry,
        front_md=row['front_md'], back_md=row['back_md'],
    ) for row in rows]


@transaction.atomic
def accept_card_proposals(*, owner, entry_id, deck_id, proposal_ids, edits=None):
    entry = Entry.objects.select_related('topic').get(
        pk=entry_id, topic__owner=owner, topic__deleted_at__isnull=True,
        deleted_at__isnull=True,
    )
    deck = Deck.objects.select_for_update().get(pk=deck_id, owner=owner)
    if deck.topic_id and deck.topic_id != entry.topic_id:
        raise ValidationError('Choose a deck for this note’s topic.')
    ids = list(dict.fromkeys(int(value) for value in proposal_ids))
    proposals = list(CardProposal.objects.select_for_update().filter(
        pk__in=ids, owner=owner, entry=entry, status=CardProposal.Status.SUGGESTED,
    ))
    if not proposals or len(proposals) != len(ids):
        raise ValidationError('Choose current proposals for this note.')
    edits = edits or {}
    created = []
    for proposal in proposals:
        front = edits.get(f'front_{proposal.pk}', proposal.front_md).strip()
        back = edits.get(f'back_{proposal.pk}', proposal.back_md).strip()
        if not front or not back:
            raise ValidationError('Card fronts and answers cannot be blank.')
        created.extend(create_cards(
            deck=deck, kind=Card.Kind.BASIC, front_md=front,
            back_md=back, source_entry=entry,
        ))
        proposal.status = CardProposal.Status.ACCEPTED
        proposal.front_md, proposal.back_md = front, back
        proposal.save(update_fields=['status', 'front_md', 'back_md'])
    return created
