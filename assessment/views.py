"""Authenticated, owner-scoped flashcard screens and mutations."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count
from django.db.models.deletion import ProtectedError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST, require_GET
from django.core.cache import cache
from uuid import uuid4
from datetime import timedelta

from core.config import feature_enabled, has
from services.llm.features import capability_enabled
from learning_logs.models import ContentTag, Entry, Tag
from learning_logs.models import Topic

from .forms import CardCreateForm, CardEditForm, CardFromSelectionForm, DeckForm
from .models import Card, CardProposal, Deck
from .models import ReviewLog, ReviewSession
from .review import start_session, session_card, grade_card, undo_grade, config_for, queue_for
from .srs import schedule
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


def _ai_suggestions_enabled(request):
    return (
        capability_enabled(request.user, 'cards', feature_flag='ai_quizzes')
        and feature_enabled('flashcards', user=request.user)
    )


@login_required
@require_POST
def cards_propose(request, entry_id):
    if not _ai_suggestions_enabled(request):
        return HttpResponse(status=404)
    entry = get_object_or_404(
        Entry.objects.select_related('topic'), pk=entry_id,
        topic__owner=request.user, topic__deleted_at__isnull=True,
        deleted_at__isnull=True,
    )
    from .ai_cards import propose_cards
    try:
        proposals = propose_cards(
            owner=request.user, entry=entry,
            count=request.POST.get('count', 5),
        )
    except ValidationError as exc:
        return HttpResponse(exc.messages[0], status=422)
    template = 'assessment/fragments/_card_proposals.html' if request.headers.get('HX-Request') == 'true' else 'assessment/card_proposals.html'
    return render(request, template, {
        'entry': entry, 'proposals': proposals,
        'decks': Deck.objects.filter(owner=request.user).order_by('name', 'pk'),
    })


@login_required
@require_POST
def cards_accept(request, entry_id):
    if not _ai_suggestions_enabled(request):
        return HttpResponse(status=404)
    from .ai_cards import accept_card_proposals
    try:
        cards = accept_card_proposals(
            owner=request.user, entry_id=entry_id,
            deck_id=request.POST.get('deck'),
            proposal_ids=request.POST.getlist('proposal'), edits=request.POST,
        )
    except CardLimitReached:
        return HttpResponse(_('This deck has reached its card limit.'), status=422)
    except (CardProposal.DoesNotExist, Deck.DoesNotExist, Entry.DoesNotExist):
        raise Http404
    except (TypeError, ValueError, ValidationError) as exc:
        message = exc.messages[0] if isinstance(exc, ValidationError) else _('Choose a valid deck and proposals.')
        return HttpResponse(message, status=422)
    messages.success(request, _('Created %(count)s card(s).') % {'count': len(cards)})
    entry = Entry.objects.get(pk=entry_id, topic__owner=request.user)
    return redirect(f"{reverse('learning_logs:topic', args=[entry.topic_id])}#entry-{entry.pk}")


@login_required
@require_POST
def cards_dismiss(request, proposal_id):
    if not _ai_suggestions_enabled(request):
        return HttpResponse(status=404)
    proposal = get_object_or_404(
        CardProposal.objects.select_related('entry', 'entry__topic'),
        pk=proposal_id, owner=request.user, entry__topic__owner=request.user,
        status=CardProposal.Status.SUGGESTED,
    )
    proposal.status = CardProposal.Status.DISMISSED
    proposal.save(update_fields=['status'])
    return HttpResponse(status=204)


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
        {'decks': page_obj.object_list, 'page_obj': page_obj, 'form': form,
         'quizzes_enabled': feature_enabled('quizzes', user=request.user) and has(request.user, 'quiz.view')},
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
        assignments__status=ContentTag.Status.ACCEPTED,
    ).distinct()
    tag_filter = request.GET.get('tag', '')
    if tag_filter:
        tagged_entries = ContentTag.objects.filter(
            content_type=entry_type,
            tag__owner=request.user,
            tag__slug=tag_filter,
            status=ContentTag.Status.ACCEPTED,
        ).values('object_id')
        cards = cards.filter(source_entry_id__in=tagged_entries)
    page_obj = Paginator(cards.order_by('pk'), 25).get_page(request.GET.get('page'))
    from analytics.retention import retention_chart_context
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
            'retention_chart': retention_chart_context(
                request.user, scope='deck', scope_id=owned_deck.pk,
                chart_id=f'deck-retention-{owned_deck.pk}',
            ),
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
    try:
        card.delete()
    except ProtectedError:
        messages.error(request, _('Cards with review history cannot be deleted. Suspend the card instead.'))
        return redirect('assessment:deck', deck_id=deck_id)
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


@login_required
def review(request):
    if not _enabled(request):
        return HttpResponse(status=404)
    topic_id = request.GET.get('topic')
    topic = None
    if topic_id is not None:
        try:
            topic_id = int(topic_id)
        except (TypeError, ValueError):
            return HttpResponse(status=404)
        topic = get_object_or_404(Topic, pk=topic_id, owner=request.user)
    active = ReviewSession.objects.filter(owner=request.user, finished_at__isnull=True).first()
    queue, catch_up = queue_for(request.user, topic_id=topic_id) if not active else ([], active.catch_up)
    return render(request, 'assessment/review_start.html', {
        'session': active, 'due_count': len(queue), 'catch_up': catch_up, 'topic': topic,
    })


@login_required
@require_POST
def review_start(request):
    if not _enabled(request):
        return HttpResponse(status=404)
    topic_id = request.POST.get('topic_id')
    if topic_id:
        try:
            topic_id = int(topic_id)
        except (TypeError, ValueError):
            return HttpResponse(status=404)
        get_object_or_404(Topic, pk=topic_id, owner=request.user)
    else:
        topic_id = None
    session = start_session(request.user, topic_id=topic_id)
    if session.finished_at:
        return redirect('assessment:review_summary', session_id=session.pk)
    return redirect('assessment:review_card', session_id=session.pk)


@login_required
@require_POST
def review_finish(request, session_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    session = get_object_or_404(ReviewSession, pk=session_id, owner=request.user)
    if session.finished_at is None:
        session.finished_at = timezone.now()
        session.save(update_fields=['finished_at'])
    return redirect('assessment:review_summary', session_id=session.pk)


@login_required
@require_GET
def review_card(request, session_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    session = get_object_or_404(ReviewSession, pk=session_id, owner=request.user)
    if session.finished_at is not None:
        return redirect('assessment:review_summary', session_id=session.pk)
    card = session_card(session)
    if card is None:
        return redirect('assessment:review_summary', session_id=session.pk)
    revealed = request.GET.get('answer') == '1'
    context = _review_context(request, session, card, revealed)
    template = 'assessment/_review_card.html' if request.htmx else 'assessment/review_card.html'
    return render(request, template, context)


def _review_context(request, session, card, revealed=False):
    cfg = config_for(request.user)
    state = {'state': 'relearning' if card.relearning else card.state,
             'interval_days': card.interval_days, 'ease': card.ease,
             'learning_step': card.learning_step, 'lapses': card.lapses,
             'relearning': card.relearning}
    previews = {}
    for grade in ReviewLog.Grade.values:
        result = schedule(grade, state, cfg)
        previews[grade] = _('%(value)s min') % {'value': result.delay_minutes} if result.delay_minutes is not None else _('%(value)s d') % {'value': result.interval_days}
    context = {'session': session, 'card': card, 'revealed': revealed,
               'position': session.queue_card_ids.index(card.pk) + 1,
               'token': uuid4(), 'config': cfg, 'previews': previews,
               'last_log': session.logs.filter(undone_at__isnull=True).last()}
    return context


@login_required
@require_POST
def review_grade(request, session_id, card_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    try:
        grade_card(user=request.user, session_id=session_id, card_id=card_id,
                   grade=request.POST.get('grade'), token=request.POST.get('token'),
                   expected_reps=request.POST.get('expected_reps'),
                   duration_ms=request.POST.get('duration_ms', 0))
    except (ReviewSession.DoesNotExist, Card.DoesNotExist):
        return HttpResponse(status=404)
    except (ValueError, TypeError):
        return HttpResponse(status=409)
    session = get_object_or_404(ReviewSession, pk=session_id, owner=request.user)
    if session.finished_at:
        if request.htmx:
            from django.urls import reverse
            response = HttpResponse(status=204)
            response['HX-Redirect'] = reverse('assessment:review_summary', args=[session.pk])
            return response
        return redirect('assessment:review_summary', session_id=session.pk)
    if request.htmx:
        card = session_card(session)
        if card:
            return render(request, 'assessment/_review_card.html', _review_context(request, session, card))
    return redirect('assessment:review_card', session_id=session.pk)


@login_required
@require_POST
def review_undo(request, session_id, token):
    if not _enabled(request):
        return HttpResponse(status=404)
    try:
        undo_grade(user=request.user, session_id=session_id, token=token)
    except (ReviewLog.DoesNotExist, ReviewSession.DoesNotExist, ValueError):
        return HttpResponse(status=409)
    if request.htmx:
        session = get_object_or_404(ReviewSession, pk=session_id, owner=request.user)
        card = session_card(session)
        if card:
            return render(request, 'assessment/_review_card.html', _review_context(request, session, card))
    return redirect('assessment:review_card', session_id=session_id)


@login_required
@require_GET
def review_summary(request, session_id):
    if not _enabled(request):
        return HttpResponse(status=404)
    session = get_object_or_404(ReviewSession, pk=session_id, owner=request.user)
    logs = session.logs.filter(undone_at__isnull=True)
    count = logs.count()
    correct = logs.exclude(grade=ReviewLog.Grade.AGAIN).count()
    from core.preferences import preferences_for
    from zoneinfo import ZoneInfo
    from .review import day_bounds
    zone = preferences_for(request.user)['timezone']
    local_day = timezone.now().astimezone(ZoneInfo(zone)).date()
    tomorrow_start, tomorrow_end = day_bounds(local_day + timedelta(days=1), zone)
    tomorrow_due = Card.objects.filter(
        deck__owner=request.user, state__in=[Card.State.LEARNING, Card.State.REVIEW],
        due_at__gte=tomorrow_start, due_at__lt=tomorrow_end,
    ).count()
    return render(request, 'assessment/review_summary.html', {
        'session': session, 'count': count, 'correct': correct,
        'accuracy': round(correct * 100 / count) if count else 0,
        'duration_ms': sum(logs.values_list('duration_ms', flat=True)),
        'duration_seconds': sum(logs.values_list('duration_ms', flat=True)) // 1000,
        'tomorrow_due': tomorrow_due,
        'complete': count >= session.initial_count,
    })


@login_required
@require_GET
def due_count(request):
    if not _enabled(request):
        return HttpResponse(status=404)
    from core.preferences import preferences_for
    from zoneinfo import ZoneInfo
    from django.utils import timezone as django_timezone
    day = django_timezone.now().astimezone(ZoneInfo(preferences_for(request.user)['timezone'])).date()
    key = f'assessment:due-count:{request.user.pk}:{day.isoformat()}'
    count = cache.get(key)
    if count is None:
        queue, _ = queue_for(request.user)
        count = len(queue)
        cache.set(key, count, 60)
    return HttpResponse(str(count), content_type='text/plain')

