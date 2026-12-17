"""Authenticated, owner-scoped flashcard screens and mutations."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.config import feature_enabled
from learning_logs.models import ContentTag, Entry, Tag

from .forms import CardCreateForm, CardEditForm, CardFromSelectionForm, DeckForm
from .models import Card, Deck
from .services import (
    CardLimitReached,
    DeckNotEmpty,
    bury_card,
    create_cards,
    delete_empty_deck,
    set_suspended,
)


def _enabled(request):
    return feature_enabled('flashcards', user=request.user)


def _owner_deck(request, deck_id):
    return get_object_or_404(Deck, pk=deck_id, owner=request.user)


def _owner_card(request, card_id):
    return get_object_or_404(
        Card.objects.select_related('deck', 'source_entry', 'source_entry__topic'),
        pk=card_id,
        deck__owner=request.user,
    )


def _form_response(request, template, context, *, status=200):
    return render(request, template, context, status=status)


@login_required
def decks(request):
    if not _enabled(request):
        return HttpResponse(status=404)
    form = DeckForm(request.POST or None, owner=request.user)
    if request.method == 'POST':
        if form.is_valid():
            deck = form.save(commit=False)
            deck.owner = request.user
            deck.save()
            messages.success(request, _('Deck created.'))
            return redirect('assessment:deck', deck_id=deck.pk)
    owned = (
        Deck.objects.filter(owner=request.user)
        .select_related('topic')
        .annotate(card_count=Count('cards'))
        .order_by('name', 'pk')
    )
    page_obj = Paginator(owned, 24).get_page(request.GET.get('page'))
    return _form_response(
        request,
        'assessment/decks.html',
        {'decks': page_obj.object_list, 'page_obj': page_obj, 'form': form},
    )


@login_required
def deck(request, deck_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    owned_deck = _owner_deck(request, deck_id)
    cards = Card.objects.filter(deck=owned_deck).select_related(
        'source_entry', 'source_entry__topic'
    )
    state_filter = request.GET.get('state', '')
    if state_filter in Card.State.values:
        cards = cards.filter(state=state_filter)
    entry_type = ContentType.objects.get_for_model(Entry)
    source_entry_ids = Card.objects.filter(
        deck=owned_deck, source_entry__isnull=False
    ).values('source_entry_id')
    tags = Tag.objects.filter(
        owner=request.user,
        assignments__content_type=entry_type,
        assignments__object_id__in=source_entry_ids,
    ).distinct()
    tag_filter = request.GET.get('tag', '')
    if tag_filter:
        tagged_entries = ContentTag.objects.filter(
            content_type=entry_type,
            tag__owner=request.user,
            tag__slug=tag_filter,
        ).values('object_id')
        cards = cards.filter(source_entry_id__in=tagged_entries)
    page_obj = Paginator(cards.order_by('pk'), 25).get_page(request.GET.get('page'))
    return _form_response(
        request,
        'assessment/deck.html',
        {
            'deck': owned_deck,
            'form': DeckForm(instance=owned_deck, owner=request.user),
            'page_obj': page_obj,
            'cards': page_obj.object_list,
            'card_count': owned_deck.cards.count(),
            'tags': tags,
            'state_filter': state_filter,
            'tag_filter': tag_filter,
            'state_choices': Card.State.choices,
            'today': timezone.localdate(),
        },
    )


@login_required
@require_POST
def deck_edit(request, deck_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    owned_deck = _owner_deck(request, deck_id)
    form = DeckForm(request.POST, instance=owned_deck, owner=request.user)
    if form.is_valid():
        form.save()
        messages.success(request, _('Deck updated.'))
    else:
        messages.error(request, _('Please correct the deck details and try again.'))
    return redirect('assessment:deck', deck_id=owned_deck.pk)


@login_required
@require_POST
def deck_delete(request, deck_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    owned_deck = _owner_deck(request, deck_id)
    try:
        delete_empty_deck(owner=request.user, deck_id=owned_deck.pk)
    except DeckNotEmpty:
        messages.error(request, _('Remove the cards before deleting this deck.'))
        return redirect('assessment:deck', deck_id=owned_deck.pk)
    messages.success(request, _('Deck deleted.'))
    return redirect('assessment:decks')


@login_required
def card_create(request, deck_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    owned_deck = _owner_deck(request, deck_id)
    form = CardCreateForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            created = create_cards(deck=owned_deck, **form.cleaned_data)
        except CardLimitReached:
            form.add_error(None, _('This deck has reached its card limit.'))
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
        else:
            messages.success(
                request,
                _('Created %(count)s card(s).') % {'count': len(created)},
            )
            return redirect('assessment:deck', deck_id=owned_deck.pk)
    return _form_response(
        request,
        'assessment/card_form.html',
        {'deck': owned_deck, 'form': form, 'is_edit': False},
        status=422 if request.method == 'POST' else 200,
    )


@login_required
def card_edit(request, card_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    card = _owner_card(request, card_id)
    form = CardEditForm(request.POST or None, instance=card)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _('Card updated.'))
        return redirect('assessment:deck', deck_id=card.deck_id)
    return _form_response(
        request,
        'assessment/card_form.html',
        {'deck': card.deck, 'card': card, 'form': form, 'is_edit': True},
        status=422 if request.method == 'POST' else 200,
    )


@login_required
@require_POST
def card_suspend(request, card_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    card = _owner_card(request, card_id)
    set_suspended(card, card.state != Card.State.SUSPENDED)
    messages.success(request, _('Card state updated.'))
    return redirect('assessment:deck', deck_id=card.deck_id)


@login_required
@require_POST
def card_bury(request, card_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    card = _owner_card(request, card_id)
    bury_card(card)
    messages.success(request, _('Card buried until tomorrow.'))
    return redirect('assessment:deck', deck_id=card.deck_id)


@login_required
@require_POST
def card_delete(request, card_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    card = _owner_card(request, card_id)
    deck_id = card.deck_id
    card.delete()
    messages.success(request, _('Card deleted.'))
    return redirect('assessment:deck', deck_id=deck_id)


@login_required
def card_from_selection(request, entry_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    entry = get_object_or_404(
        Entry.objects.select_related('topic'),
        pk=entry_id,
        topic__owner=request.user,
        topic__deleted_at__isnull=True,
    )
    if not Deck.objects.filter(owner=request.user).exists():
        messages.info(request, _('Create a deck before making your first card.'))
        return redirect('assessment:decks')
    form = CardFromSelectionForm(
        request.POST or None,
        owner=request.user,
        entry=entry,
    )
    if request.method == 'POST' and form.is_valid():
        try:
            create_cards(
                deck=form.cleaned_data['deck'],
                kind=Card.Kind.BASIC,
                front_md=form.cleaned_data['front_md'],
                back_md=form.cleaned_data['back_md'],
                source_entry=entry,
            )
        except CardLimitReached:
            form.add_error(None, _('This deck has reached its card limit.'))
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
        else:
            messages.success(request, _('Card created from your note.'))
            return redirect(f"{reverse_topic(entry)}#entry-{entry.pk}")
    return _form_response(
        request,
        'assessment/card_from_selection.html',
        {'entry': entry, 'form': form},
        status=422 if request.method == 'POST' else 200,
    )


def reverse_topic(entry):
    from django.urls import reverse

    return reverse('learning_logs:topic', args=[entry.topic_id])

