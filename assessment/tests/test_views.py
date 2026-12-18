import pytest
from django.urls import reverse

from assessment.models import Card, Deck
from learning_logs.models import ContentTag, Entry, Tag, Topic
from django.contrib.contenttypes.models import ContentType

pytestmark = pytest.mark.django_db


def test_flashcard_routes_are_flagged_and_owner_scoped(
    client, user, other_user, flashcards_enabled
):
    foreign_deck = Deck.objects.create(owner=other_user, name='Private')
    card = Card.objects.create(deck=foreign_deck, front_md='Private', back_md='Answer')
    client.force_login(user)

    assert client.get(reverse('assessment:deck', args=[foreign_deck.pk])).status_code == 404
    assert client.get(reverse('assessment:card_edit', args=[card.pk])).status_code == 404

    flashcards_enabled.enabled = False
    flashcards_enabled.save()
    assert client.get(reverse('assessment:decks')).status_code == 404


def test_deck_page_shows_deck_scoped_retention_chart(client, user, flashcards_enabled):
    deck = Deck.objects.create(owner=user, name='History')
    client.force_login(user)
    response = client.get(reverse('assessment:deck', args=[deck.pk]))
    assert response.status_code == 200
    assert 'Observed review retention' in response.content.decode()
    assert 'No review history in this window yet.' in response.content.decode()


def test_create_deck_basic_card_and_card_from_selection(
    client, user, topic, entry, flashcards_enabled
):
    client.force_login(user)
    response = client.post(
        reverse('assessment:decks'), {'name': 'Biology', 'topic': topic.pk}
    )
    deck = Deck.objects.get(owner=user)
    assert response.status_code == 302
    assert response.url == reverse('assessment:deck', args=[deck.pk])

    response = client.post(
        reverse('assessment:card_create', args=[deck.pk]),
        {'kind': Card.Kind.BASIC, 'front_md': 'What is ATP?', 'back_md': 'Cell energy.'},
    )
    card = Card.objects.get(deck=deck)
    assert response.status_code == 302
    assert card.front_md == 'What is ATP?'

    response = client.post(
        reverse('assessment:card_from_selection', args=[entry.pk]),
        {'deck': deck.pk, 'front_md': 'Cellulose', 'back_md': 'A plant cell wall polymer.'},
    )
    selected = Card.objects.get(deck=deck, source_entry=entry)
    assert response.status_code == 302
    assert selected.front_md == 'Cellulose'


def test_deck_and_card_edit_pages_render_safe_card_content(
    client, user, topic, entry, flashcards_enabled
):
    deck = Deck.objects.create(owner=user, name='Biology', topic=topic)
    card = Card.objects.create(
        deck=deck,
        front_md='What builds a cell wall?',
        back_md='Cellulose.',
        source_entry=entry,
    )
    client.force_login(user)

    library = client.get(reverse('assessment:decks'))
    detail = client.get(reverse('assessment:deck', args=[deck.pk]))
    editor = client.get(reverse('assessment:card_edit', args=[card.pk]))
    selection = client.get(reverse('assessment:card_from_selection', args=[entry.pk]))
    assert [response.status_code for response in (library, detail, editor, selection)] == [200] * 4
    assert b'What builds a cell wall?' in detail.content
    assert b'Cellulose.' in detail.content
    assert b'name="front_md"' in selection.content


def test_selection_rejects_another_users_entry(client, user, other_user, flashcards_enabled):
    foreign_topic = Topic.objects.create(owner=other_user, text='Private')
    foreign_entry = Entry.objects.create(
        topic=foreign_topic, body_markdown='Private source note.'
    )
    client.force_login(user)
    response = client.post(
        reverse('assessment:card_from_selection', args=[foreign_entry.pk]),
        {'front_md': 'Private source', 'back_md': 'Answer'},
    )
    assert response.status_code == 404


def test_card_suspend_bury_delete_and_deck_delete_are_post_only(
    client, user, flashcards_enabled
):
    deck = Deck.objects.create(owner=user, name='Biology')
    card = Card.objects.create(deck=deck, front_md='Q', back_md='A')
    client.force_login(user)
    assert client.get(reverse('assessment:card_suspend', args=[card.pk])).status_code == 405
    assert client.post(reverse('assessment:card_suspend', args=[card.pk])).status_code == 302
    card.refresh_from_db()
    assert card.state == Card.State.SUSPENDED
    assert client.post(reverse('assessment:card_bury', args=[card.pk])).status_code == 302
    card.refresh_from_db()
    assert card.buried_until is not None

    # Non-empty decks cannot be deleted; deleting the card first makes the
    # explicit POST action available.
    assert client.post(reverse('assessment:deck_delete', args=[deck.pk])).status_code == 302
    assert Deck.objects.filter(pk=deck.pk).exists()
    assert client.post(reverse('assessment:card_delete', args=[card.pk])).status_code == 302
    assert client.post(reverse('assessment:deck_delete', args=[deck.pk])).status_code == 302
    assert not Deck.objects.filter(pk=deck.pk).exists()


def test_edit_routes_update_records_and_reject_invalid_forms(
    client, user, topic, flashcards_enabled
):
    deck = Deck.objects.create(owner=user, name='Before')
    card = Card.objects.create(deck=deck, front_md='Old front', back_md='Old back')
    client.force_login(user)

    response = client.post(
        reverse('assessment:deck_edit', args=[deck.pk]),
        {'name': 'After', 'topic': topic.pk},
    )
    assert response.status_code == 302
    deck.refresh_from_db()
    assert deck.name == 'After'
    response = client.post(
        reverse('assessment:deck_edit', args=[deck.pk]),
        {'name': '   ', 'topic': ''},
    )
    assert response.status_code == 302
    deck.refresh_from_db()
    assert deck.name == 'After'

    response = client.post(
        reverse('assessment:card_edit', args=[card.pk]),
        {'front_md': 'New front', 'back_md': 'New back'},
    )
    card.refresh_from_db()
    assert response.status_code == 302
    assert card.front_md == 'New front'
    assert card.front_html == '<p>New front</p>'
    invalid = client.post(
        reverse('assessment:card_edit', args=[card.pk]),
        {'front_md': ' ', 'back_md': ''},
    )
    assert invalid.status_code == 422


def test_create_forms_cover_cloze_errors_and_empty_front(
    client, user, flashcards_enabled
):
    deck = Deck.objects.create(owner=user, name='Forms')
    client.force_login(user)
    response = client.post(
        reverse('assessment:card_create', args=[deck.pk]),
        {'kind': Card.Kind.CLOZE, 'front_md': '{{c1::broken', 'back_md': ''},
    )
    assert response.status_code == 422
    assert b'cloze' in response.content.lower()
    response = client.post(
        reverse('assessment:card_create', args=[deck.pk]),
        {'kind': Card.Kind.BASIC, 'front_md': ' ', 'back_md': 'Answer'},
    )
    assert response.status_code == 422


def test_selection_requires_deck_and_valid_owned_fields(
    client, user, entry, flashcards_enabled
):
    client.force_login(user)
    response = client.get(reverse('assessment:card_from_selection', args=[entry.pk]))
    assert response.status_code == 302
    assert response.url == reverse('assessment:decks')

    deck = Deck.objects.create(owner=user, name='Selection')
    response = client.post(
        reverse('assessment:card_from_selection', args=[entry.pk]),
        {'deck': deck.pk, 'front_md': '', 'back_md': ''},
    )
    assert response.status_code == 422


def test_invalid_state_filter_and_empty_deck_delete(
    client, user, flashcards_enabled
):
    deck = Deck.objects.create(owner=user, name='Empty')
    client.force_login(user)
    response = client.get(
        reverse('assessment:deck', args=[deck.pk]), {'state': 'invalid'}
    )
    assert response.status_code == 200
    assert client.post(reverse('assessment:deck_delete', args=[deck.pk])).status_code == 302
    assert not Deck.objects.filter(pk=deck.pk).exists()


def test_feature_flag_hides_every_mutation_route(client, user, topic, entry, flashcards_enabled):
    deck = Deck.objects.create(owner=user, name='Disabled')
    card = Card.objects.create(deck=deck, front_md='Q', back_md='A')
    client.force_login(user)
    flashcards_enabled.enabled = False
    flashcards_enabled.save(update_fields=['enabled'])
    urls = (
        reverse('assessment:deck', args=[deck.pk]),
        reverse('assessment:deck_edit', args=[deck.pk]),
        reverse('assessment:deck_delete', args=[deck.pk]),
        reverse('assessment:card_create', args=[deck.pk]),
        reverse('assessment:card_edit', args=[card.pk]),
        reverse('assessment:card_suspend', args=[card.pk]),
        reverse('assessment:card_bury', args=[card.pk]),
        reverse('assessment:card_delete', args=[card.pk]),
        reverse('assessment:card_from_selection', args=[entry.pk]),
    )
    responses = [client.post(url) if url.endswith(('edit/', 'delete/', 'suspend/', 'bury/')) else client.get(url) for url in urls]
    assert all(response.status_code == 404 for response in responses)


@pytest.mark.parametrize('exception', ['limit', 'invalid'])
def test_card_create_shows_service_validation_errors(
    client, user, flashcards_enabled, monkeypatch, exception
):
    from django.core.exceptions import ValidationError

    from assessment import views
    from assessment.services import CardLimitReached

    deck = Deck.objects.create(owner=user, name='Errors')
    client.force_login(user)
    error = CardLimitReached() if exception == 'limit' else ValidationError('Invalid source')
    monkeypatch.setattr(views, 'create_cards', lambda **kwargs: (_ for _ in ()).throw(error))
    response = client.post(
        reverse('assessment:card_create', args=[deck.pk]),
        {'kind': Card.Kind.BASIC, 'front_md': 'Question', 'back_md': 'Answer'},
    )
    assert response.status_code == 422


def test_selection_create_handles_deck_limit(client, user, entry, flashcards_enabled, monkeypatch):
    from assessment import views
    from assessment.services import CardLimitReached

    deck = Deck.objects.create(owner=user, name='Capped')
    client.force_login(user)
    monkeypatch.setattr(views, 'create_cards', lambda **kwargs: (_ for _ in ()).throw(CardLimitReached()))
    response = client.post(
        reverse('assessment:card_from_selection', args=[entry.pk]),
        {'deck': deck.pk, 'front_md': 'Selected', 'back_md': 'Answer'},
    )
    assert response.status_code == 422


def test_selection_create_handles_source_validation(client, user, entry, flashcards_enabled, monkeypatch):
    from django.core.exceptions import ValidationError

    from assessment import views

    deck = Deck.objects.create(owner=user, name='Invalid source')
    client.force_login(user)
    monkeypatch.setattr(
        views,
        'create_cards',
        lambda **kwargs: (_ for _ in ()).throw(ValidationError('Source unavailable')),
    )
    response = client.post(
        reverse('assessment:card_from_selection', args=[entry.pk]),
        {'deck': deck.pk, 'front_md': 'Selected', 'back_md': 'Answer'},
    )
    assert response.status_code == 422


def test_deck_cards_filter_by_state_and_source_entry_tag(
    client, user, entry, flashcards_enabled
):
    deck = Deck.objects.create(owner=user, name='Tagged deck')
    tagged = Card.objects.create(
        deck=deck, front_md='Tagged question', back_md='Tagged answer', source_entry=entry
    )
    tagged.state = Card.State.REVIEW
    tagged.save(update_fields=['state', 'updated_at'])
    Card.objects.create(deck=deck, front_md='Other question', back_md='Other answer')
    tag = Tag.objects.create(owner=user, name='Cell biology', slug='cell-biology')
    ContentTag.objects.create(
        tag=tag,
        content_type=ContentType.objects.get_for_model(Entry),
        object_id=entry.pk,
    )
    client.force_login(user)

    filtered = client.get(
        reverse('assessment:deck', args=[deck.pk]), {'tag': 'cell-biology'}
    )
    assert b'Tagged question' in filtered.content
    assert b'Other question' not in filtered.content
    filtered = client.get(
        reverse('assessment:deck', args=[deck.pk]), {'state': Card.State.NEW}
    )
    assert filtered.status_code == 200
    assert b'Tagged question' not in filtered.content
    reviewed = client.get(
        reverse('assessment:deck', args=[deck.pk]), {'state': Card.State.REVIEW}
    )
    assert b'Tagged question' in reviewed.content




def test_review_start_get_does_not_create_session(client, user, flashcards_enabled):
    from assessment.models import ReviewSession
    client.force_login(user)
    response = client.get('/flashcards/review/')
    assert response.status_code == 200
    assert ReviewSession.objects.filter(owner=user).count() == 0
