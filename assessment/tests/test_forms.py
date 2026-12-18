import pytest

from assessment.forms import CardCreateForm, CardEditForm, CardFromSelectionForm, DeckForm
from assessment.models import Card, Deck
from core import rendering
from core.rendering import RenderInputTooLarge
from learning_logs.models import Topic

pytestmark = pytest.mark.django_db


def test_form_validation_for_blank_text_and_owned_topics(user, other_user):
    deck = Deck.objects.create(owner=user, name='Cards')
    foreign_topic = Topic.objects.create(owner=other_user, text='Foreign')
    form = DeckForm({'name': '   ', 'topic': ''}, owner=user)
    assert not form.is_valid()
    assert 'name' in form.errors

    form = DeckForm({'name': 'Study', 'topic': foreign_topic.pk}, owner=user)
    form.fields['topic'].queryset = Topic.objects.all()
    assert not form.is_valid()
    assert 'topic' in form.errors

    basic = CardCreateForm({'kind': Card.Kind.BASIC, 'front_md': 'Question', 'back_md': ''})
    assert not basic.is_valid()
    assert 'back_md' in basic.errors
    empty = CardCreateForm({'kind': Card.Kind.BASIC, 'front_md': ' ', 'back_md': 'Answer'})
    assert not empty.is_valid()

    card = Card.objects.create(deck=deck, front_md='Front', back_md='Back')
    edited = CardEditForm({'front_md': 'New front', 'back_md': ' '}, instance=card)
    assert not edited.is_valid()
    assert 'back_md' in edited.errors


def test_markdown_size_guards_cover_configured_and_renderer_limits(
    user, entry, monkeypatch
):
    monkeypatch.setattr('assessment.forms.max_editor_chars', lambda: 3)
    too_long = CardCreateForm(
        {'kind': Card.Kind.BASIC, 'front_md': 'four', 'back_md': 'ok'}
    )
    assert not too_long.is_valid()
    assert 'front_md' in too_long.errors

    def too_large(_value):
        raise RenderInputTooLarge('render input exceeded')

    monkeypatch.setattr(rendering, 'check_renderable', too_large)
    form = CardCreateForm(
        {'kind': Card.Kind.BASIC, 'front_md': 'q', 'back_md': 'a'}
    )
    assert not form.is_valid()
    assert 'render input exceeded' in str(form.errors)


def test_selection_form_requires_owned_deck_text_and_answer(user, entry):
    deck = Deck.objects.create(owner=user, name='Owned')
    form = CardFromSelectionForm(
        {'deck': deck.pk, 'front_md': ' ', 'back_md': ' '}, owner=user, entry=entry
    )
    assert not form.is_valid()
    assert {'front_md', 'back_md'} <= set(form.errors)

    long_form = CardFromSelectionForm(
        {'deck': deck.pk, 'front_md': 'x' * 10001, 'back_md': 'answer'},
        owner=user,
        entry=entry,
    )
    assert not long_form.is_valid()
    assert '10,000' in str(long_form.errors)
