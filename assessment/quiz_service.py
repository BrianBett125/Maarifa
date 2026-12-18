"""Deterministic quiz authoring and immutable attempt services."""

import random
import secrets
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.translation import gettext as _

from core.config import settings

from .models import Choice, Question, QuizAttempt


OPEN_GRADES = {'correct', 'partial', 'incorrect'}
SCORE_QUANTUM = Decimal('0.0001')


def max_questions(user=None):
    value = settings.get('quizzes.max_questions', scope=user, default=100)
    try:
        return min(1000, max(1, int(value)))
    except (TypeError, ValueError, OverflowError):
        return 100


@transaction.atomic
def save_question(quiz, cleaned_data, *, question=None):
    """Create or replace one question and its choices as one validated write."""
    if question is not None and question.quiz_id != quiz.pk:
        raise ValidationError(_('That question does not belong to this quiz.'))
    if question is None:
        if quiz.questions.count() >= max_questions(quiz.owner):
            raise ValidationError(_('This quiz has reached the configured question limit.'))
        last_position = quiz.questions.aggregate(last=Max('position'))['last']
        position = (last_position if last_position is not None else -1) + 1
        question = Question(quiz=quiz, position=position)
    question.kind = cleaned_data['kind']
    question.prompt_md = cleaned_data['prompt_md']
    question.explanation_md = cleaned_data.get('explanation_md', '')
    question.save()
    question.choices.all().delete()
    choices = cleaned_data.get('choice_options', [])
    correct_choice = cleaned_data.get('correct_choice')
    Choice.objects.bulk_create([
        Choice(
            question=question,
            text=text,
            is_correct=(index == correct_choice),
            position=index - 1,
        )
        for index, text in enumerate(choices, start=1)
    ])
    question.full_clean()
    return question


@transaction.atomic
def move_question(quiz, question, direction):
    if question.quiz_id != quiz.pk or direction not in {'up', 'down'}:
        raise ValidationError(_('Choose a valid question and direction.'))
    questions = list(quiz.questions.order_by('position', 'pk'))
    index = next(i for i, item in enumerate(questions) if item.pk == question.pk)
    swap_index = index - 1 if direction == 'up' else index + 1
    if not 0 <= swap_index < len(questions):
        return False
    questions[index], questions[swap_index] = questions[swap_index], questions[index]
    # Stage every position above the live range so the unique order constraint
    # cannot reject an otherwise valid two-row swap.
    for offset, item in enumerate(questions):
        Question.objects.filter(pk=item.pk).update(position=30000 + offset)
    for position, item in enumerate(questions):
        Question.objects.filter(pk=item.pk).update(position=position)
    return True


def _question_snapshots(quiz, seed):
    snapshots = []
    for question in quiz.questions.prefetch_related('choices').order_by('position', 'pk'):
        choices = list(question.choices.order_by('position', 'pk'))
        random.Random(f'{seed}:{question.pk}').shuffle(choices)
        snapshots.append({
            'id': question.pk,
            'kind': question.kind,
            'prompt_md': question.prompt_md,
            'explanation_md': question.explanation_md,
            'grading_rubric': question.grading_rubric,
            'choices': [
                {'id': choice.pk, 'text': choice.text, 'correct': choice.is_correct}
                for choice in choices
            ],
        })
    return snapshots


@transaction.atomic
def start_attempt(quiz, user, start_token):
    """Create an idempotent attempt with immutable question/choice snapshots."""
    existing = QuizAttempt.objects.select_for_update().filter(
        user=user, start_token=start_token,
    ).first()
    if existing:
        if existing.quiz_id != quiz.pk:
            raise ValidationError(_('This start token was already used.'))
        return existing
    questions = list(quiz.questions.prefetch_related('choices').order_by('position', 'pk'))
    if not questions:
        raise ValidationError(_('Add at least one question before starting this quiz.'))
    for question in questions:
        question.full_clean()
    seed = secrets.randbits(63)
    snapshots = _question_snapshots(quiz, seed)
    return QuizAttempt.objects.create(
        quiz=quiz,
        user=user,
        shuffle_seed=seed,
        source_topic_id=quiz.topic_id,
        question_count=len(snapshots),
        answers={'questions': snapshots, 'responses': {}},
        start_token=start_token,
    )


def _locked_attempt(user, attempt_id):
    return QuizAttempt.objects.select_for_update().select_related('quiz').get(
        pk=attempt_id, user=user,
    )


@transaction.atomic
def save_answer(*, user, attempt_id, question_id, choice_id=None, response_text=None):
    attempt = _locked_attempt(user, attempt_id)
    if attempt.finished_at:
        raise ValidationError(_('This quiz attempt is complete and cannot be changed.'))
    question = next(
        (item for item in attempt.answers.get('questions', []) if item.get('id') == question_id),
        None,
    )
    if question is None:
        raise ValidationError(_('That question is not part of this attempt.'))
    responses = dict(attempt.answers.get('responses', {}))
    if question['kind'] == Question.Kind.MULTIPLE_CHOICE:
        valid_ids = {item['id'] for item in question['choices']}
        if isinstance(choice_id, bool) or choice_id not in valid_ids:
            raise ValidationError(_('Choose one of the listed answers.'))
        responses[str(question_id)] = {'choice_id': choice_id}
    elif question['kind'] == Question.Kind.OPEN:
        if response_text is None or not response_text.strip():
            raise ValidationError(_('Enter an answer before continuing.'))
        if len(response_text) > 20_000:
            raise ValidationError(_('Answers must be 20,000 characters or fewer.'))
        responses[str(question_id)] = {'text': response_text}
    else:
        raise ValidationError(_('This question type is not supported.'))
    attempt.answers = {**attempt.answers, 'responses': responses}
    attempt.save(update_fields=['answers'])
    return attempt


@transaction.atomic
def finalize_attempt(*, user, attempt_id, open_grades, ai_grades=None):
    """Score once, store open-question grades and feedback, and freeze the attempt."""
    attempt = _locked_attempt(user, attempt_id)
    if attempt.finished_at:
        return attempt
    questions = attempt.answers.get('questions', [])
    responses = dict(attempt.answers.get('responses', {}))
    expected_ids = {str(question['id']) for question in questions}
    if set(responses) != expected_ids:
        raise ValidationError(_('Answer every question before submitting the quiz.'))
    open_ids = {str(q['id']) for q in questions if q['kind'] == Question.Kind.OPEN}
    ai_grades = ai_grades or {}
    if set(ai_grades) - open_ids or set(open_grades) != open_ids - set(ai_grades):
        raise ValidationError(_('Self-grade every open-ended answer before submitting.'))

    points = Decimal('0')
    missed = 0
    for question in questions:
        question_id = str(question['id'])
        response = dict(responses[question_id])
        if question['kind'] == Question.Kind.MULTIPLE_CHOICE:
            correct_id = next(choice['id'] for choice in question['choices'] if choice['correct'])
            is_correct = response['choice_id'] == correct_id
            points += Decimal(int(is_correct))
            missed += int(not is_correct)
        else:
            ai_grade = ai_grades.get(question_id)
            grade = ai_grade['grade'] if ai_grade else open_grades.get(question_id)
            if grade not in OPEN_GRADES:
                raise ValidationError(_('Choose Correct, Partial, or Incorrect for each open answer.'))
            if ai_grade:
                response['ai_grade'] = grade
                response['ai_feedback'] = ai_grade['feedback'][:1000]
            else:
                response['self_grade'] = grade
            points += {
                'correct': Decimal('1'),
                'partial': Decimal('0.5'),
                'incorrect': Decimal('0'),
            }[grade]
            missed += int(grade != 'correct')
        responses[question_id] = response

    total = len(questions)
    attempt.answers = {**attempt.answers, 'responses': responses}
    attempt.question_count = total
    attempt.missed_count = missed
    attempt.score = (points / Decimal(total)).quantize(SCORE_QUANTUM, rounding=ROUND_HALF_UP)
    attempt.finished_at = timezone.now()
    attempt.save(update_fields=['answers', 'question_count', 'missed_count', 'score', 'finished_at'])
    return attempt
