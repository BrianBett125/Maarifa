from datetime import datetime, time, timezone as dt_timezone
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse
from django.core.cache import cache
from django.utils import timezone

from analytics.models import RetentionMetric
from assessment.confidence import latest_confidence, record_confidence
from assessment.models import Choice, Question, Quiz, QuizAttempt, SelfAssessment
from assessment.needs_review import needs_review_items
from assessment.quiz_forms import QuestionForm, QuizForm
from assessment.quiz_service import (
    _question_snapshots, finalize_attempt, max_questions, move_question, save_answer,
    save_question, start_attempt,
)
from assessment import quiz_service
from core.models import FeatureFlag
from core.preferences import preferences_for
from core.rbac import assign_owner_role
from learning_logs.models import Entry, Topic

pytestmark = pytest.mark.django_db


def _flag(key, enabled=True):
    row = FeatureFlag.objects.update_or_create(
        key=key, defaults={'enabled': enabled, 'rollout': {}},
    )[0]
    cache.delete(f'feature-flag:{key}')
    return row


def _flags(*, quizzes=True, confidence=True, flashcards=False):
    _flag('quizzes', quizzes)
    _flag('self_assessment', confidence)
    _flag('flashcards', flashcards)


def _question(quiz, kind=Question.Kind.MULTIPLE_CHOICE, *, position=0):
    question = Question.objects.create(
        quiz=quiz, kind=kind, prompt_md=f'Prompt {position}',
        explanation_md='Model answer', position=position,
    )
    if kind == Question.Kind.MULTIPLE_CHOICE:
        Choice.objects.create(question=question, text=f'Wrong {position}', position=0)
        Choice.objects.create(
            question=question, text=f'Right {position}', is_correct=True, position=1,
        )
    return question


def _quiz(user, topic=None, *, title='Recall'):
    return Quiz.objects.create(owner=user, title=title, topic=topic)


def test_quiz_form_scopes_topics_and_requires_title(user, other_user):
    topic = Topic.objects.create(owner=user, text='Owned')
    foreign = Topic.objects.create(owner=other_user, text='Foreign')
    form = QuizForm(data={'title': '  Cells ', 'topic': str(foreign.pk)}, owner=user)
    assert not form.is_valid()
    assert 'topic' in form.errors
    valid = QuizForm(data={'title': '  Cells ', 'topic': str(topic.pk)}, owner=user)
    assert valid.is_valid(), valid.errors
    quiz = valid.save()
    assert (quiz.owner, quiz.title, quiz.topic) == (user, 'Cells', topic)
    blank = QuizForm(data={'title': '  ', 'topic': ''}, owner=user)
    assert not blank.is_valid()
    assert 'title' in blank.errors
    trimmed = QuizForm(data={'title': '  Science  ', 'topic': ''}, owner=user)
    assert trimmed.is_valid(), trimmed.errors
    deferred = trimmed.save(commit=False)
    assert deferred.pk is None and deferred.owner == user


def test_multiple_choice_question_requires_two_choices_and_one_correct(user):
    quiz = _quiz(user)
    base = {
        'kind': 'mc', 'prompt_md': 'Choose one', 'explanation_md': '',
        'choice_options': 'Only choice', 'correct_choice': '1',
    }
    form = QuestionForm(data=base)
    assert not form.is_valid()
    assert 'choice_options' in form.errors
    base['choice_options'] = 'First\nSecond'
    base['correct_choice'] = '3'
    form = QuestionForm(data=base)
    assert not form.is_valid()
    assert 'correct_choice' in form.errors
    base['correct_choice'] = '2'
    form = QuestionForm(data=base)
    assert form.is_valid(), form.errors
    question = save_question(quiz, form.cleaned_data)
    assert question.choices.filter(is_correct=True).count() == 1
    assert question.choices.count() == 2
    with pytest.raises(ValidationError, match='exactly one correct'):
        question.choices.filter(is_correct=True).update(is_correct=False)
        question.refresh_from_db()
        question.full_clean()
    for invalid_choices in ('First\nfirst', f'{"x" * 501}\nSecond'):
        invalid = QuestionForm(data={**base, 'choice_options': invalid_choices, 'correct_choice': '1'})
        assert not invalid.is_valid()
        assert 'choice_options' in invalid.errors


def test_open_question_requires_model_answer_and_rejects_choices(user):
    quiz = _quiz(user)
    form = QuestionForm(data={
        'kind': 'open', 'prompt_md': 'Explain', 'explanation_md': '',
        'choice_options': '', 'correct_choice': '',
    })
    assert not form.is_valid()
    assert 'explanation_md' in form.errors
    form = QuestionForm(data={
        'kind': 'open', 'prompt_md': 'Explain', 'explanation_md': 'Because',
        'choice_options': 'Option one', 'correct_choice': '',
    })
    assert not form.is_valid()
    assert 'choice_options' in form.errors
    form = QuestionForm(data={
        'kind': 'open', 'prompt_md': 'Explain', 'explanation_md': 'Because',
        'choice_options': '', 'correct_choice': '',
    })
    assert form.is_valid(), form.errors
    question = save_question(quiz, form.cleaned_data)
    assert question.kind == Question.Kind.OPEN
    assert question.choices.count() == 0
    blank_prompt = QuestionForm(data={
        'kind': 'open', 'prompt_md': '   ', 'explanation_md': 'Because',
        'choice_options': '', 'correct_choice': '',
    })
    assert not blank_prompt.is_valid() and 'prompt_md' in blank_prompt.errors
    long_prompt = QuestionForm(data={
        'kind': 'open', 'prompt_md': 'x' * 200_001, 'explanation_md': 'Because',
        'choice_options': '', 'correct_choice': '',
    })
    assert not long_prompt.is_valid() and 'prompt_md' in long_prompt.errors
    long_explanation = QuestionForm(data={
        'kind': 'open', 'prompt_md': 'Explain', 'explanation_md': 'x' * 200_001,
        'choice_options': '', 'correct_choice': '',
    })
    assert not long_explanation.is_valid() and 'explanation_md' in long_explanation.errors
    long_choices = QuestionForm(data={
        'kind': 'mc', 'prompt_md': 'Pick', 'explanation_md': '',
        'choice_options': 'x' * 200_001, 'correct_choice': '1',
    })
    assert not long_choices.is_valid() and 'choice_options' in long_choices.errors


def test_start_token_is_idempotent_and_choice_order_is_seeded(user, topic):
    quiz = _quiz(user, topic)
    question = _question(quiz)
    token = uuid4()
    first = start_attempt(quiz, user, token)
    duplicate = start_attempt(quiz, user, token)
    assert first.pk == duplicate.pk
    assert QuizAttempt.objects.filter(user=user, quiz=quiz).count() == 1
    assert _question_snapshots(quiz, 123456) == _question_snapshots(quiz, 123456)
    assert first.shuffle_seed >= 0
    assert first.answers['questions'][0]['id'] == question.pk
    with pytest.raises(ValidationError, match='already used'):
        start_attempt(_quiz(user, title='Another quiz'), user, token)


def test_attempt_snapshot_scoring_immutability_and_idempotent_submit(user, topic):
    quiz = _quiz(user, topic)
    mc = _question(quiz, position=0)
    opened = _question(quiz, Question.Kind.OPEN, position=1)
    attempt = start_attempt(quiz, user, uuid4())
    snapshots = attempt.answers['questions']
    mc_snapshot = next(row for row in snapshots if row['id'] == mc.pk)
    open_snapshot = next(row for row in snapshots if row['id'] == opened.pk)
    wrong_choice = next(row for row in mc_snapshot['choices'] if not row['correct'])
    save_answer(
        user=user, attempt_id=attempt.pk, question_id=mc.pk, choice_id=wrong_choice['id'],
    )
    save_answer(
        user=user, attempt_id=attempt.pk, question_id=opened.pk, response_text='My answer',
    )
    with pytest.raises(ValidationError, match='Self-grade every open'):
        finalize_attempt(user=user, attempt_id=attempt.pk, open_grades={})
    with pytest.raises(ValidationError, match='Correct, Partial, or Incorrect'):
        finalize_attempt(
            user=user, attempt_id=attempt.pk, open_grades={str(opened.pk): 'unknown'},
        )
    finished = finalize_attempt(
        user=user, attempt_id=attempt.pk, open_grades={str(opened.pk): 'partial'},
    )
    assert finished.score == Decimal('0.2500')
    assert finished.missed_count == 2
    previous_answers = finished.answers
    duplicate = finalize_attempt(
        user=user, attempt_id=attempt.pk, open_grades={str(opened.pk): 'correct'},
    )
    assert duplicate.score == Decimal('0.2500')
    assert duplicate.answers == previous_answers
    with pytest.raises(ValidationError, match='immutable'):
        duplicate.save()
    # Editing the source quiz does not rewrite the immutable attempt snapshot.
    mc.prompt_md = 'Changed later'
    mc.save()
    finished.refresh_from_db()
    assert next(row for row in finished.answers['questions'] if row['id'] == mc.pk)['prompt_md'] == 'Prompt 0'
    assert open_snapshot['explanation_md'] == 'Model answer'


def test_question_order_swap_preserves_positions_and_rejects_foreign_question(user, other_user):
    quiz = _quiz(user)
    first = _question(quiz, position=0)
    second = _question(quiz, position=1)
    other_quiz = _quiz(other_user, title='Foreign')
    foreign = _question(other_quiz)
    assert move_question(quiz, second, 'up')
    assert list(quiz.questions.values_list('pk', 'position')) == [
        (second.pk, 0), (first.pk, 1),
    ]
    with pytest.raises(ValidationError):
        move_question(quiz, foreign, 'down')
    assert not move_question(quiz, second, 'up')


def test_confidence_records_full_history_and_latest_rating(user, other_user, topic, entry):
    token = uuid4()
    first = record_confidence(
        user=user, kind='topic', object_id=topic.pk, confidence=2, token=token,
    )
    assert record_confidence(
        user=user, kind='topic', object_id=topic.pk, confidence=2, token=token,
    ).pk == first.pk
    record_confidence(
        user=user, kind='topic', object_id=topic.pk, confidence=4, token=uuid4(),
    )
    record_confidence(
        user=user, kind='entry', object_id=entry.pk, confidence=1, token=uuid4(),
    )
    assert SelfAssessment.objects.filter(user=user).count() == 3
    assert latest_confidence(user, Topic, [topic.pk]) == {topic.pk: 4}
    assert latest_confidence(user, Entry, [entry.pk]) == {entry.pk: 1}
    assert latest_confidence(user, Topic, []) == {}
    foreign_topic = Topic.objects.create(owner=other_user, text='Private')
    with pytest.raises(Topic.DoesNotExist):
        record_confidence(
            user=user, kind='topic', object_id=foreign_topic.pk,
            confidence=3, token=uuid4(),
        )


def test_confidence_model_validates_target_type_owner_and_range(user, other_user, entry):
    content_type = ContentType.objects.get_for_model(Entry)
    invalid = SelfAssessment(
        user=user, content_type=content_type, object_id=entry.pk,
        confidence=6, token=uuid4(),
    )
    with pytest.raises(ValidationError):
        invalid.full_clean()
    foreign_entry = Entry.objects.create(
        topic=Topic.objects.create(owner=other_user, text='Other'),
        title='Private', body_markdown='Private',
    )
    invalid = SelfAssessment(
        user=user, content_type=content_type, object_id=foreign_entry.pk,
        confidence=3, token=uuid4(),
    )
    with pytest.raises(ValidationError, match='Choose content you own'):
        invalid.full_clean()


def test_ranked_needs_review_combines_latest_confidence_quiz_misses_and_retention(
    user, other_user, topic, entry,
):
    _flags(quizzes=True, confidence=True, flashcards=True)
    quiz = _quiz(user, topic)
    mc = _question(quiz)
    attempt = start_attempt(quiz, user, uuid4())
    snapshot = attempt.answers['questions'][0]
    wrong = next(row for row in snapshot['choices'] if not row['correct'])
    save_answer(user=user, attempt_id=attempt.pk, question_id=mc.pk, choice_id=wrong['id'])
    finalize_attempt(user=user, attempt_id=attempt.pk, open_grades={})
    record_confidence(user=user, kind='topic', object_id=topic.pk, confidence=4, token=uuid4())
    record_confidence(user=user, kind='topic', object_id=topic.pk, confidence=2, token=uuid4())
    record_confidence(user=user, kind='entry', object_id=entry.pk, confidence=1, token=uuid4())
    other_topic = Topic.objects.create(owner=other_user, text='Other')
    other_quiz = _quiz(other_user, other_topic, title='Other quiz')
    other_question = _question(other_quiz)
    other_attempt = start_attempt(other_quiz, other_user, uuid4())
    other_snapshot = other_attempt.answers['questions'][0]
    other_wrong = next(row for row in other_snapshot['choices'] if not row['correct'])
    save_answer(
        user=other_user, attempt_id=other_attempt.pk,
        question_id=other_question.pk, choice_id=other_wrong['id'],
    )
    finalize_attempt(user=other_user, attempt_id=other_attempt.pk, open_grades={})
    zone = ZoneInfo(preferences_for(user)['timezone'])
    anchor = datetime.combine(
        datetime.now(dt_timezone.utc).astimezone(zone).date(), time.min, tzinfo=zone,
    ).astimezone(dt_timezone.utc)
    RetentionMetric.objects.create(
        user=user, scope=RetentionMetric.Scope.TOPIC, scope_id=topic.pk,
        retention=Decimal('0.2000'), sample_count=2, success_count=0,
        window_days=30, computed_at=anchor,
    )
    RetentionMetric.objects.create(
        user=other_user, scope=RetentionMetric.Scope.TOPIC, scope_id=other_topic.pk,
        retention=Decimal('0.0000'), sample_count=50, success_count=0,
        window_days=30, computed_at=anchor,
    )
    ranked = needs_review_items(user)
    assert [(row['kind'], row['object_id']) for row in ranked] == [
        ('entry', entry.pk), ('topic', topic.pk),
    ]
    topic_row = ranked[1]
    assert topic_row['confidence'] == 2
    assert topic_row['quiz_answered'] == 1 and topic_row['quiz_misses'] == 1
    assert topic_row['retention'] == Decimal('0.2000')
    assert ranked[0]['severity'] == pytest.approx(1.0)
    assert other_topic.pk not in {row['object_id'] for row in ranked}


def test_quiz_endpoints_are_flagged_owner_scoped_and_idempotent(user, other_user, topic):
    client = Client()
    client.force_login(user)
    quiz = _quiz(user, topic)
    question = _question(quiz)
    list_url = reverse('assessment:quizzes')
    _flag('quizzes', False)
    assert client.get(list_url).status_code == 404
    _flags()
    assert client.get(list_url).status_code == 200
    foreign_quiz = _quiz(other_user, title='Private quiz')
    assert client.get(reverse('assessment:quiz_detail', args=[foreign_quiz.pk])).status_code == 404
    token = uuid4()
    start_url = reverse('assessment:quiz_attempt_start', args=[quiz.pk])
    response = client.post(start_url, {'start_token': token})
    assert response.status_code == 302
    attempt = QuizAttempt.objects.get(user=user, quiz=quiz)
    assert client.post(start_url, {'start_token': token}).url == response.url
    assert QuizAttempt.objects.filter(user=user, quiz=quiz).count() == 1
    assert client.get(reverse('assessment:quiz_take', args=[quiz.pk, attempt.pk])).status_code == 200
    resume = client.get(reverse('assessment:quiz_result', args=[quiz.pk, attempt.pk]))
    assert resume.status_code == 302
    assert resume.url.endswith(f'/attempts/{attempt.pk}/?step=0')
    _question(foreign_quiz)
    other_attempt = start_attempt(foreign_quiz, other_user, uuid4())
    assert client.get(
        reverse('assessment:quiz_take', args=[foreign_quiz.pk, other_attempt.pk])
    ).status_code == 404
    assert question.pk in [row['id'] for row in attempt.answers['questions']]


def test_quiz_answer_is_one_question_per_htmx_swap_and_does_not_leak_key(user, topic):
    _flags()
    quiz = _quiz(user, topic)
    question = _question(quiz)
    attempt = start_attempt(quiz, user, uuid4())
    url = reverse('assessment:quiz_take', args=[quiz.pk, attempt.pk])
    response = Client()
    response.force_login(user)
    page = response.get(url)
    assert b'Prompt 0' in page.content
    assert b'Correct answer' not in page.content
    assert b'Next question' not in page.content
    htmx = response.post(
        reverse('assessment:quiz_answer', args=[quiz.pk, attempt.pk, question.pk]),
        {
            'step': '0',
            'choice_id': str(attempt.answers['questions'][0]['choices'][0]['id']),
        },
        HTTP_HX_REQUEST='true',
    )
    assert htmx.status_code == 200
    assert b'quiz-step' in htmx.content or b'quiz-finalize' in htmx.content
    assert b'correct' not in htmx.content.lower()


def test_confidence_route_uses_self_assessment_flag_and_owner_scope(user, other_user, topic):
    client = Client()
    client.force_login(user)
    url = reverse('assess', args=['topic', topic.pk])
    token = uuid4()
    payload = {'confidence': '3', 'token': token}
    assert client.post(url, payload).status_code == 404
    _flag('self_assessment')
    foreign_topic = Topic.objects.create(owner=other_user, text='Hidden')
    assert client.post(
        reverse('assess', args=['topic', foreign_topic.pk]), payload,
    ).status_code == 404
    assert client.post(url, {'confidence': '7', 'token': uuid4()}).status_code == 400
    response = client.post(url, payload)
    assert response.status_code == 302
    assert response.url == reverse('learning_logs:topic', args=[topic.pk])
    assert client.post(url, payload).status_code == 302
    assert SelfAssessment.objects.filter(user=user, token=token).count() == 1


def test_quiz_pages_require_rbac_in_addition_to_owner_and_feature_flags(user):
    _flags()
    user.role_assignments.all().delete()
    client = Client()
    client.force_login(user)
    assert client.get(reverse('assessment:quizzes')).status_code == 404
    assign_owner_role(user)
    quiz = _quiz(user)
    assert client.get(reverse('assessment:quiz_detail', args=[quiz.pk])).status_code == 200


def test_quiz_and_question_authoring_routes_cover_create_edit_order_delete(user, monkeypatch):
    from assessment import quiz_views

    _flags()
    client = Client()
    client.force_login(user)
    create_url = reverse('assessment:quiz_create')
    assert client.get(create_url).status_code == 200
    assert client.put(create_url).status_code == 405
    assert client.post(create_url, {'title': ' ', 'topic': ''}).status_code == 200
    created = client.post(create_url, {'title': 'Plants', 'topic': ''})
    quiz = Quiz.objects.get(owner=user, title='Plants')
    assert created.url == reverse('assessment:quiz_edit', args=[quiz.pk])
    assert client.get(reverse('assessment:quiz_edit', args=[quiz.pk])).status_code == 200
    assert client.put(reverse('assessment:quiz_edit', args=[quiz.pk])).status_code == 405
    edited = client.post(
        reverse('assessment:quiz_edit', args=[quiz.pk]),
        {'title': 'Plant cells', 'topic': ''},
    )
    assert edited.url == reverse('assessment:quiz_detail', args=[quiz.pk])

    question_url = reverse('assessment:question_create', args=[quiz.pk])
    assert client.get(question_url).status_code == 200
    assert client.put(question_url).status_code == 405
    assert client.post(question_url, {'kind': 'mc', 'prompt_md': 'Only prompt'}).status_code == 200
    mc_payload = {
        'kind': 'mc', 'prompt_md': 'What supports a cell?', 'explanation_md': 'Cellulose.',
        'choice_options': 'Cellulose\nChlorophyll', 'correct_choice': '1',
    }
    assert client.post(question_url, mc_payload).url == reverse('assessment:quiz_edit', args=[quiz.pk])
    first = quiz.questions.get()
    open_payload = {
        'kind': 'open', 'prompt_md': 'Name the wall material.', 'explanation_md': 'Cellulose.',
        'choice_options': '', 'correct_choice': '',
    }
    assert client.post(question_url, open_payload).status_code == 302
    second = quiz.questions.get(position=1)
    monkeypatch.setattr(quiz_views, 'max_questions', lambda _user: 1)
    monkeypatch.setattr(quiz_service, 'max_questions', lambda _user: 1)
    rejected = client.post(question_url, mc_payload)
    assert rejected.status_code == 200 and rejected.context['form'].non_field_errors()

    edit_url = reverse('assessment:question_edit', args=[quiz.pk, first.pk])
    assert client.get(edit_url).status_code == 200
    assert client.put(edit_url).status_code == 405
    assert client.post(edit_url, mc_payload).status_code == 302
    with monkeypatch.context() as patcher:
        patcher.setattr(
            quiz_views, 'save_question',
            lambda *args, **kwargs: (_ for _ in ()).throw(ValidationError('Invalid update')),
        )
        rejected_edit = client.post(edit_url, mc_payload)
    assert rejected_edit.status_code == 200
    assert client.post(
        reverse('assessment:question_move', args=[quiz.pk, second.pk, 'up']),
    ).url == reverse('assessment:quiz_edit', args=[quiz.pk])
    assert quiz.questions.get(pk=second.pk).position == 0
    client.post(reverse('assessment:question_move', args=[quiz.pk, second.pk, 'up']))
    client.post(reverse('assessment:question_move', args=[quiz.pk, second.pk, 'sideways']))
    assert client.get(reverse('assessment:quiz_detail', args=[quiz.pk])).status_code == 200
    assert client.post(reverse('assessment:question_delete', args=[quiz.pk, first.pk])).status_code == 302
    assert client.post(reverse('assessment:quiz_delete', args=[quiz.pk])).url == reverse('assessment:quizzes')

    protected = _quiz(user, title='Attempted')
    _question(protected)
    start_attempt(protected, user, uuid4())
    response = client.post(reverse('assessment:quiz_delete', args=[protected.pk]))
    assert response.url == reverse('assessment:quiz_detail', args=[protected.pk])


def test_attempt_views_cover_validation_self_grading_and_htmx(user, topic):
    _flags()
    quiz = _quiz(user, topic)
    mc = _question(quiz, position=0)
    opened = _question(quiz, Question.Kind.OPEN, position=1)
    attempt = start_attempt(quiz, user, uuid4())
    client = Client()
    client.force_login(user)
    take_url = reverse('assessment:quiz_take', args=[quiz.pk, attempt.pk])
    assert client.get(take_url, {'step': 'bad'}).status_code == 404
    assert client.get(take_url, {'step': '99'}).status_code == 404
    htmx_page = client.get(take_url, HTTP_HX_REQUEST='true')
    assert htmx_page.status_code == 200 and 'HX-Request' in htmx_page['Vary']

    start_url = reverse('assessment:quiz_attempt_start', args=[quiz.pk])
    assert client.post(start_url, {'start_token': 'broken'}).status_code == 302
    empty = _quiz(user, title='Empty')
    assert client.post(start_url, {'start_token': uuid4()}).status_code == 302
    assert client.post(
        reverse('assessment:quiz_attempt_start', args=[empty.pk]), {'start_token': uuid4()},
    ).status_code == 302

    answer_mc = reverse('assessment:quiz_answer', args=[quiz.pk, attempt.pk, mc.pk])
    wrong_question = client.post(answer_mc, {'step': '1', 'choice_id': '1'})
    assert wrong_question.status_code == 422
    bad_choice = client.post(answer_mc, {'step': '0', 'choice_id': 'not-a-number'})
    assert bad_choice.status_code == 422
    chosen = attempt.answers['questions'][0]['choices'][0]['id']
    next_response = client.post(answer_mc, {'step': '0', 'choice_id': str(chosen)})
    assert next_response.status_code == 302 and '?step=1' in next_response.url
    open_url = reverse('assessment:quiz_answer', args=[quiz.pk, attempt.pk, opened.pk])
    assert client.post(open_url, {'step': '1', 'response_text': ''}).status_code == 422
    assert client.post(open_url, {'step': '1', 'response_text': 'Cellulose'}).url == reverse(
        'assessment:quiz_result', args=[quiz.pk, attempt.pk],
    )
    result_url = reverse('assessment:quiz_result', args=[quiz.pk, attempt.pk])
    assert client.get(result_url).status_code == 200
    submit_url = reverse('assessment:quiz_submit', args=[quiz.pk, attempt.pk])
    assert client.post(submit_url, {}).status_code == 422
    invalid_htmx_grade = client.post(
        submit_url, {f'grade_{opened.pk}': 'unknown'}, HTTP_HX_REQUEST='true',
    )
    assert invalid_htmx_grade.status_code == 200 and 'HX-Request' in invalid_htmx_grade['Vary']
    assert client.post(submit_url, {f'grade_{opened.pk}': 'correct'}).url == result_url
    assert client.get(result_url).status_code == 200
    assert client.get(take_url).url == result_url

    htmx_attempt = start_attempt(quiz, user, uuid4())
    snapshot = htmx_attempt.answers['questions'][0]
    answer_url = reverse('assessment:quiz_answer', args=[quiz.pk, htmx_attempt.pk, mc.pk])
    response = client.post(
        answer_url,
        {'step': '0', 'choice_id': str(snapshot['choices'][0]['id'])},
        HTTP_HX_REQUEST='true',
    )
    assert response.status_code == 200 and 'HX-Request' in response['Vary']
    open_snapshot = htmx_attempt.answers['questions'][1]
    response = client.post(
        reverse('assessment:quiz_answer', args=[quiz.pk, htmx_attempt.pk, opened.pk]),
        {'step': '1', 'response_text': 'Cellulose'},
        HTTP_HX_REQUEST='true',
    )
    assert response.status_code == 200
    response = client.post(
        reverse('assessment:quiz_submit', args=[quiz.pk, htmx_attempt.pk]),
        {f'grade_{open_snapshot["id"]}': 'partial'},
        HTTP_HX_REQUEST='true',
    )
    assert response.status_code == 200 and b'Quiz complete' in response.content


def test_quiz_assessment_and_rank_validation_edges(user, topic, entry):
    from assessment.needs_review import rank_needs_review

    _flags()
    client = Client()
    client.force_login(user)
    url = reverse('assess', args=['topic', topic.pk])
    token = uuid4()
    assert client.post(url, {'confidence': '3', 'token': 'bad'}).status_code == 400
    assert client.post(reverse('assess', args=['unknown', topic.pk]), {
        'confidence': '3', 'token': uuid4(),
    }).status_code == 400
    assert client.post(reverse('assess', args=['entry', entry.pk]), {
        'confidence': '3', 'token': token,
    }).url == reverse('learning_logs:topic', args=[topic.pk])
    assert client.post(url, {'confidence': '4', 'token': token}).status_code == 400

    question = _question(_quiz(user))
    with pytest.raises(ValidationError, match='Choice text cannot be blank'):
        Choice(question=question, text=' ', is_correct=False).full_clean()
    open_question = _question(_quiz(user), Question.Kind.OPEN)
    with pytest.raises(ValidationError, match='Choices belong to multiple-choice'):
        Choice(question=open_question, text='Invalid').full_clean()

    for invalid in (0, 6):
        item = SelfAssessment(
            user=user, content_type=ContentType.objects.get_for_model(Topic),
            object_id=topic.pk, confidence=invalid, token=uuid4(),
        )
        with pytest.raises(ValidationError):
            item.full_clean()

    assert rank_needs_review(None) == []
    assert rank_needs_review([
        {'kind': 'topic', 'object_id': 1, 'retention': float('nan'), 'retention_samples': 3},
    ]) == []
    assert rank_needs_review([None, {'kind': 'bad', 'object_id': 1}]) == []
    assert len(needs_review_items(user, limit='bad')) == len(needs_review_items(user, limit=5))


def test_quiz_model_service_and_render_validation_edges(user, other_user, topic, monkeypatch):
    foreign_topic = Topic.objects.create(owner=other_user, text='Foreign')
    invalid_quiz = Quiz(owner=user, title='Cross owner', topic=foreign_topic)
    with pytest.raises(ValidationError, match='Choose a topic you own'):
        invalid_quiz.full_clean()

    quiz = _quiz(user, topic)
    open_question = _question(quiz, Question.Kind.OPEN)
    Choice.objects.create(question=open_question, text='Invalid option')
    with pytest.raises(ValidationError, match='Open-ended questions cannot have choices'):
        open_question.full_clean()
    open_question.choices.all().delete()
    attempt = QuizAttempt(
        quiz=quiz, user=other_user, shuffle_seed=1, source_topic_id=topic.pk,
    )
    with pytest.raises(ValidationError, match='only attempt a quiz you own'):
        attempt.full_clean()
    mismatched_topic_attempt = QuizAttempt(
        quiz=_quiz(user, title='Topic source check'), user=user,
        shuffle_seed=2, source_topic_id=foreign_topic.pk,
    )
    with pytest.raises(ValidationError, match='topic must belong'):
        mismatched_topic_attempt.full_clean()
    unsupported = SelfAssessment(
        user=user, content_type=ContentType.objects.get_for_model(Quiz),
        object_id=quiz.pk, confidence=3, token=uuid4(),
    )
    with pytest.raises(ValidationError, match='only be recorded for a topic or entry'):
        unsupported.full_clean()
    missing_type = SelfAssessment(user=user, object_id=topic.pk, confidence=3, token=uuid4())
    with pytest.raises(ValidationError):
        missing_type.full_clean()

    form = QuestionForm(data={
        'kind': 'open', 'prompt_md': 'Question', 'explanation_md': 'Answer',
        'choice_options': '', 'correct_choice': '',
    })
    assert form.is_valid(), form.errors
    monkeypatch.setattr(quiz_service.settings, 'get', lambda *args, **kwargs: 'invalid')
    assert max_questions(user) == 100
    monkeypatch.setattr(quiz_service.settings, 'get', lambda *args, **kwargs: 1)
    limited_quiz = _quiz(user, title='Limited')
    save_question(limited_quiz, form.cleaned_data)
    with pytest.raises(ValidationError, match='configured question limit'):
        save_question(limited_quiz, form.cleaned_data)
    other_question = _question(_quiz(other_user, title='Other question'))
    with pytest.raises(ValidationError, match='does not belong to this quiz'):
        save_question(quiz, form.cleaned_data, question=other_question)

    attempt = start_attempt(quiz, user, uuid4())
    with pytest.raises(ValidationError, match='not part of this attempt'):
        save_answer(user=user, attempt_id=attempt.pk, question_id=99999, response_text='Answer')
    with pytest.raises(ValidationError, match='20,000 characters'):
        save_answer(
            user=user, attempt_id=attempt.pk, question_id=attempt.answers['questions'][0]['id'],
            response_text='x' * 20_001,
        )
    with pytest.raises(ValidationError, match='Answer every question'):
        finalize_attempt(user=user, attempt_id=attempt.pk, open_grades={})

    completed = _quiz(user, title='Completed')
    mc = _question(completed)
    completed_attempt = start_attempt(completed, user, uuid4())
    choice_id = completed_attempt.answers['questions'][0]['choices'][0]['id']
    save_answer(user=user, attempt_id=completed_attempt.pk, question_id=mc.pk, choice_id=choice_id)
    finalize_attempt(user=user, attempt_id=completed_attempt.pk, open_grades={})
    with pytest.raises(ValidationError, match='complete and cannot be changed'):
        save_answer(user=user, attempt_id=completed_attempt.pk, question_id=mc.pk, choice_id=choice_id)

    content_type = ContentType.objects.get_for_model(Topic)
    orphan = Topic.objects.create(owner=user, text='Deleted topic')
    orphan.deleted_at = timezone.now()
    orphan.save(update_fields=['deleted_at'])
    invalid_assessment = SelfAssessment(
        user=user, content_type=content_type, object_id=orphan.pk, confidence=3, token=uuid4(),
    )
    with pytest.raises(ValidationError, match='Choose content you own'):
        invalid_assessment.full_clean()

    form = QuestionForm(data={
        'kind': 'open', 'prompt_md': 'Question', 'explanation_md': '*' * 8_001,
        'choice_options': '', 'correct_choice': '',
    })
    assert not form.is_valid() and 'explanation_md' in form.errors
