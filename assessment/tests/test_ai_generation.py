import pytest
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from core.models import FeatureFlag, Setting
from core.config import settings as app_settings
from assessment.ai_generation import default_quiz_count, generate_quiz
from assessment.ai_cards import accept_card_proposals, propose_cards
from assessment.models import Card, CardProposal, Deck, Question, Quiz
from assessment.quiz_service import finalize_attempt, save_answer, start_attempt
from learning_logs.models import Entry, Topic

pytestmark = pytest.mark.django_db


@pytest.fixture
def entry(user):
    topic = Topic.objects.create(owner=user, text='Science')
    return Entry.objects.create(topic=topic, title='Plants', body_markdown='Plants use sunlight.')


def test_generation_persists_valid_owner_scoped_quiz(user, entry, monkeypatch):
    monkeypatch.setattr('assessment.ai_generation.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'questions': [
            {'kind': 'mc', 'prompt_md': 'What do plants use?', 'explanation_md': 'Sunlight.',
             'choices': [{'text': 'Sunlight', 'is_correct': True}, {'text': 'Moonlight', 'is_correct': False}]},
            {'kind': 'open', 'prompt_md': 'Explain photosynthesis.', 'explanation_md': 'Plants convert light.',
             'model_answer': 'They convert light to energy.', 'grading_rubric': 'Correct: energy conversion; partial: mentions light.'},
        ]},
    })

    quiz = generate_quiz(owner=user, entry=entry, count=2, types=['mc', 'open'], difficulty='medium')

    assert quiz.owner == user and quiz.topic == entry.topic and quiz.source == Quiz.Source.AI
    questions = list(quiz.questions.order_by('position'))
    assert [question.kind for question in questions] == [Question.Kind.MULTIPLE_CHOICE, Question.Kind.OPEN]
    assert questions[0].choices.filter(is_correct=True).count() == 1
    assert questions[1].grading_rubric


def test_generation_rejects_answer_key_with_multiple_correct_choices(user, entry, monkeypatch):
    monkeypatch.setattr('assessment.ai_generation.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'questions': [{
            'kind': 'mc', 'prompt_md': 'Pick one', 'explanation_md': '',
            'choices': [{'text': 'A', 'is_correct': True}, {'text': 'B', 'is_correct': True}],
        }]},
    })

    with pytest.raises(ValidationError, match='exactly one'):
        generate_quiz(owner=user, entry=entry, count=1, types=['mc'], difficulty='easy')

    assert not Quiz.objects.exists()


def test_card_proposals_create_no_cards_until_selected_and_accepted(user, entry, monkeypatch):
    monkeypatch.setattr('assessment.ai_cards.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'cards': [
            {'front_md': 'Question?', 'back_md': 'Answer.'},
            {'front_md': 'Another?', 'back_md': 'Another answer.'},
        ]},
    })
    proposals = propose_cards(owner=user, entry=entry, count=2)
    deck = Deck.objects.create(owner=user, name='Biology', topic=entry.topic)
    assert len(proposals) == 2
    assert not Card.objects.exists()

    cards = accept_card_proposals(
        owner=user, entry_id=entry.pk, deck_id=deck.pk,
        proposal_ids=[proposals[0].pk],
        edits={f'front_{proposals[0].pk}': 'Edited front?', f'back_{proposals[0].pk}': 'Edited answer.'},
    )

    assert len(cards) == 1 and cards[0].source_entry == entry
    assert cards[0].front_md == 'Edited front?'
    proposals[0].refresh_from_db()
    proposals[1].refresh_from_db()
    assert proposals[0].status == CardProposal.Status.ACCEPTED
    assert proposals[1].status == CardProposal.Status.SUGGESTED


@pytest.mark.parametrize('count', ['bad', 0, 21])
def test_card_proposal_count_is_bounded(user, entry, count):
    with pytest.raises(ValidationError):
        propose_cards(owner=user, entry=entry, count=count)


def test_card_proposals_fail_soft_on_gateway_and_output_errors(user, entry, monkeypatch):
    monkeypatch.setattr('assessment.ai_cards.gateway.call', lambda *args, **kwargs: {
        'ok': False, 'error': {'message': 'Model unavailable.'},
    })
    with pytest.raises(ValidationError, match='unavailable'):
        propose_cards(owner=user, entry=entry)
    monkeypatch.setattr('assessment.ai_cards.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'cards': []},
    })
    with pytest.raises(ValidationError, match='invalid'):
        propose_cards(owner=user, entry=entry)


def test_card_proposal_is_discarded_when_source_changes_during_generation(user, entry, monkeypatch):
    def mutate_source(*args, **kwargs):
        entry.body_markdown = 'Changed during model generation.'
        entry.save()
        return {'ok': True, 'result': {'cards': [{'front_md': 'Q?', 'back_md': 'A.'}]}}

    monkeypatch.setattr('assessment.ai_cards.gateway.call', mutate_source)
    with pytest.raises(ValidationError, match='changed during'):
        propose_cards(owner=user, entry=entry)
    assert not CardProposal.objects.exists()


def test_card_proposal_is_discarded_when_source_is_deleted_during_generation(user, entry, monkeypatch):
    def delete_source(*args, **kwargs):
        from django.utils import timezone

        Entry.all_objects.filter(pk=entry.pk).update(deleted_at=timezone.now())
        return {'ok': True, 'result': {'cards': [{'front_md': 'Q?', 'back_md': 'A.'}]}}

    monkeypatch.setattr('assessment.ai_cards.gateway.call', delete_source)
    with pytest.raises(ValidationError, match='no longer available'):
        propose_cards(owner=user, entry=entry, count=1)
    assert not CardProposal.objects.exists()


def test_card_acceptance_rejects_wrong_deck_empty_selection_and_blank_edit(user, entry):
    proposal = CardProposal.objects.create(owner=user, entry=entry, front_md='Q?', back_md='A.')
    foreign_deck = Deck.objects.create(
        owner=user, name='Other topic',
        topic=Topic.objects.create(owner=user, text='Other topic'),
    )
    with pytest.raises(ValidationError, match='topic'):
        accept_card_proposals(
            owner=user, entry_id=entry.pk, deck_id=foreign_deck.pk,
            proposal_ids=[proposal.pk],
        )
    deck = Deck.objects.create(owner=user, name='Biology', topic=entry.topic)
    with pytest.raises(ValidationError, match='current proposals'):
        accept_card_proposals(owner=user, entry_id=entry.pk, deck_id=deck.pk, proposal_ids=[])
    with pytest.raises(ValidationError, match='cannot be blank'):
        accept_card_proposals(
            owner=user, entry_id=entry.pk, deck_id=deck.pk,
            proposal_ids=[proposal.pk], edits={f'front_{proposal.pk}': ' '},
        )


def test_quiz_generation_rejects_invalid_inputs_and_gateway_errors(user, other_user, entry, monkeypatch):
    with pytest.raises(ValidationError):
        generate_quiz(owner=user, entry=entry, count=0, types=['mc'], difficulty='easy')
    with pytest.raises(ValidationError):
        generate_quiz(owner=user, entry=entry, count=1, types=['unsupported'], difficulty='easy')
    foreign_entry = Entry.objects.create(
        topic=Topic.objects.create(owner=other_user, text='Private'), body_markdown='Private',
    )
    with pytest.raises(ValidationError, match='own'):
        generate_quiz(owner=user, entry=foreign_entry, count=1, types=['mc'], difficulty='easy')
    monkeypatch.setattr('assessment.ai_generation.gateway.call', lambda *args, **kwargs: {
        'ok': False, 'error': {'message': 'AI unavailable.'},
    })
    with pytest.raises(ValidationError, match='unavailable'):
        generate_quiz(owner=user, entry=entry, count=1, types=['mc'], difficulty='easy')
    monkeypatch.setattr('assessment.ai_generation.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'questions': []},
    })
    with pytest.raises(ValidationError, match='question count'):
        generate_quiz(owner=user, entry=entry, count=1, types=['mc'], difficulty='easy')


def test_quiz_generation_discards_stale_source_and_honors_configured_question_limit(user, entry, monkeypatch):
    Setting.objects.update_or_create(
        key='quizzes.max_questions', scope_type='global', scope_id=None,
        defaults={'value': 1, 'value_type': 'int'},
    )
    with pytest.raises(ValidationError, match='configured quiz'):
        generate_quiz(owner=user, entry=entry, count=2, types=['mc'], difficulty='easy')
    Setting.objects.filter(key='quizzes.max_questions').delete()
    cache.clear()

    def mutate_source(*args, **kwargs):
        entry.body_markdown = 'Changed during model generation.'
        entry.save()
        return {'ok': True, 'result': {'questions': [{
            'kind': 'open', 'prompt_md': 'What?', 'explanation_md': 'Answer.',
            'model_answer': 'Answer.', 'grading_rubric': 'Correct: answer.',
        }]}}

    monkeypatch.setattr('assessment.ai_generation.gateway.call', mutate_source)
    with pytest.raises(ValidationError, match='changed during'):
        generate_quiz(owner=user, entry=entry, count=1, types=['open'], difficulty='easy')
    assert not Quiz.objects.exists()


def test_quiz_generation_rejects_deleted_source_and_unsupported_question_kind(user, entry, monkeypatch):
    def delete_source(*args, **kwargs):
        from django.utils import timezone

        Entry.all_objects.filter(pk=entry.pk).update(deleted_at=timezone.now())
        return {'ok': True, 'result': {'questions': [{
            'kind': 'mc', 'prompt_md': 'Q?', 'explanation_md': '',
            'choices': [{'text': 'A', 'is_correct': True}, {'text': 'B', 'is_correct': False}],
        }]}}

    monkeypatch.setattr('assessment.ai_generation.gateway.call', delete_source)
    with pytest.raises(ValidationError, match='no longer available'):
        generate_quiz(owner=user, entry=entry, count=1, types=['mc'], difficulty='easy')

    Entry.all_objects.filter(pk=entry.pk).update(deleted_at=None)
    entry.refresh_from_db()
    monkeypatch.setattr('assessment.ai_generation.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'questions': [{
            'kind': 'unexpected', 'prompt_md': 'Q?', 'explanation_md': '',
        }]},
    })
    with pytest.raises(ValidationError, match='unsupported question type'):
        generate_quiz(owner=user, entry=entry, count=1, types=['mc'], difficulty='easy')
    assert not Quiz.objects.exists()


def test_ai_grade_is_scored_and_stored_on_immutable_attempt(user, entry, monkeypatch):
    monkeypatch.setattr('assessment.ai_generation.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'questions': [{
            'kind': 'open', 'prompt_md': 'What do plants use?', 'explanation_md': 'Sunlight.',
            'model_answer': 'Sunlight.', 'grading_rubric': 'Correct: sunlight.',
        }]},
    })
    quiz = generate_quiz(owner=user, entry=entry, count=1, types=['open'], difficulty='easy')
    question = quiz.questions.get()
    attempt = start_attempt(quiz, user, uuid4())
    save_answer(user=user, attempt_id=attempt.pk, question_id=question.pk, response_text='Sunlight')

    completed = finalize_attempt(
        user=user, attempt_id=attempt.pk, open_grades={},
        ai_grades={str(question.pk): {'grade': 'correct', 'feedback': 'You named sunlight.'}},
    )

    assert completed.score == 1
    assert completed.answers['responses'][str(question.pk)]['ai_grade'] == 'correct'
    assert completed.answers['responses'][str(question.pk)]['ai_feedback'] == 'You named sunlight.'


def _set_flags(**flags):
    for key, enabled in flags.items():
        FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': enabled, 'rollout': {}})
        cache.delete(f'feature-flag:{key}')


def test_default_quiz_count_uses_safe_configured_bounds(user):
    assert default_quiz_count(user) == 5
    Setting.objects.update_or_create(
        key='ai.quiz_default_count', scope_type='global', scope_id=None,
        defaults={'value': 99, 'value_type': 'int'},
    )
    assert default_quiz_count(user) == 20
    Setting.objects.update_or_create(
        key='ai.quiz_default_count', scope_type='global', scope_id=None,
        defaults={'value': 'bad', 'value_type': 'str'},
    )
    assert default_quiz_count(user) == 5


def test_quiz_generate_route_is_owner_scoped_and_feature_gated(user, other_user, entry, monkeypatch):
    client = Client()
    client.force_login(user)
    url = reverse('assessment:quiz_generate', args=[entry.pk])
    _set_flags(ai_quizzes=False, quizzes=False)
    assert client.post(url, {'count': 1, 'types': ['mc']}).status_code == 404
    _set_flags(ai=True, ai_quizzes=True, quizzes=False)
    assert client.post(url, {'count': 1, 'types': ['mc']}).status_code == 404
    _set_flags(ai=True, ai_quizzes=True, quizzes=True)
    assert client.post(url, {'count': 1, 'types': ['mc'], 'difficulty': 'extreme'}).status_code == 422
    assert client.post(url, {'count': 'bad', 'types': ['mc']}).status_code == 422
    monkeypatch.setattr('assessment.ai_generation.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'questions': [{
            'kind': 'mc', 'prompt_md': 'What do plants use?', 'explanation_md': 'Sunlight.',
            'choices': [{'text': 'Sunlight', 'is_correct': True}, {'text': 'Moonlight', 'is_correct': False}],
        }]},
    })
    response = client.post(url, {'count': 1, 'types': ['mc'], 'difficulty': 'easy'})
    assert response.status_code == 302
    assert Quiz.objects.filter(owner=user, source=Quiz.Source.AI).count() == 1
    foreign_topic = Topic.objects.create(owner=other_user, text='Private')
    foreign_entry = Entry.objects.create(topic=foreign_topic, body_markdown='Private')
    assert client.post(
        reverse('assessment:quiz_generate', args=[foreign_entry.pk]),
        {'count': 1, 'types': ['mc']},
    ).status_code == 404


def test_ai_quiz_submit_stores_gateway_grade_and_retries_on_provider_error(user, entry, monkeypatch):
    _set_flags(ai=True, ai_quizzes=True, quizzes=True)
    monkeypatch.setattr('assessment.ai_generation.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'questions': [{
            'kind': 'open', 'prompt_md': 'What do plants use?', 'explanation_md': 'Sunlight.',
            'model_answer': 'Sunlight.', 'grading_rubric': 'Correct: sunlight.',
        }]},
    })
    quiz = generate_quiz(owner=user, entry=entry, count=1, types=['open'], difficulty='easy')
    question = quiz.questions.get()
    attempt = start_attempt(quiz, user, uuid4())
    save_answer(user=user, attempt_id=attempt.pk, question_id=question.pk, response_text='Sunlight')
    client = Client()
    client.force_login(user)
    _set_flags(quizzes=True)
    get_setting = app_settings.get

    def invalid_context_limit(key, *args, **kwargs):
        if key == 'ai.context_max_chars':
            raise ValueError('invalid setting')
        return get_setting(key, *args, **kwargs)

    monkeypatch.setattr('assessment.quiz_views.app_settings.get', invalid_context_limit)
    url = reverse('assessment:quiz_submit', args=[quiz.pk, attempt.pk])
    monkeypatch.setattr('assessment.quiz_views.llm_gateway.call', lambda *args, **kwargs: {
        'ok': False, 'error': {'message': 'AI is unavailable, try again.'},
    })
    assert client.post(url, {}).status_code == 503
    htmx_error = client.post(url, {}, HTTP_HX_REQUEST='true')
    assert htmx_error.status_code == 200 and b'AI is unavailable' in htmx_error.content
    attempt.refresh_from_db()
    assert attempt.finished_at is None
    monkeypatch.setattr('assessment.quiz_views.llm_gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'grades': [
            {'grade': 'correct', 'feedback': 'You identified sunlight.'},
        ]},
    })
    response = client.post(url, {})
    assert response.status_code == 302
    attempt.refresh_from_db()
    assert attempt.score == 1
    assert attempt.answers['responses'][str(question.pk)]['ai_feedback'] == 'You identified sunlight.'


def test_card_proposals_are_not_cards_until_owner_accepts(user, other_user, entry, monkeypatch):
    _set_flags(ai=True, ai_quizzes=True, flashcards=True)
    monkeypatch.setattr('assessment.ai_cards.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'cards': [{'front_md': 'Prompt?', 'back_md': 'Answer.'}]},
    })
    client = Client()
    client.force_login(user)
    _set_flags(ai=False, ai_quizzes=False, flashcards=False)
    assert client.post(reverse('assessment:cards_propose', args=[entry.pk]), {'count': 1}).status_code == 404
    _set_flags(ai=True, ai_quizzes=True, flashcards=True)
    assert client.post(reverse('assessment:cards_propose', args=[entry.pk]), {'count': 'bad'}).status_code == 422
    response = client.post(reverse('assessment:cards_propose', args=[entry.pk]), {'count': 1})
    proposal = CardProposal.objects.get(owner=user, entry=entry)
    assert response.status_code == 200
    assert not Card.objects.exists()
    foreign_topic = Topic.objects.create(owner=other_user, text='Private')
    foreign_entry = Entry.objects.create(topic=foreign_topic, body_markdown='Private')
    assert client.post(reverse('assessment:cards_accept', args=[foreign_entry.pk]), {
        'deck': '', 'proposal': [proposal.pk],
    }).status_code == 404
    deck = Deck.objects.create(owner=user, name='Biology', topic=entry.topic)
    accepted = client.post(reverse('assessment:cards_accept', args=[entry.pk]), {
        'deck': deck.pk, 'proposal': [proposal.pk],
        f'front_{proposal.pk}': 'Edited?', f'back_{proposal.pk}': 'Edited answer.',
    })
    assert accepted.status_code == 302
    card = Card.objects.get(source_entry=entry)
    proposal.refresh_from_db()
    assert card.front_md == 'Edited?'
    assert proposal.status == CardProposal.Status.ACCEPTED

    dismissed = CardProposal.objects.create(owner=user, entry=entry, front_md='Dismiss?', back_md='No.')
    dismissal = client.post(reverse('assessment:cards_dismiss', args=[dismissed.pk]))
    dismissed.refresh_from_db()
    assert dismissal.status_code == 204
    assert dismissed.status == CardProposal.Status.DISMISSED
