"""Validated, owner-scoped AI quiz generation."""

import hashlib

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.text import Truncator

from core.config import settings
from learning_logs.models import Entry
from services.llm import gateway

from .models import Choice, Question, Quiz
from .quiz_service import max_questions


def default_quiz_count(owner):
    try:
        return max(1, min(20, int(settings.get('ai.quiz_default_count', scope=owner, default=5))))
    except (TypeError, ValueError, OverflowError):
        return 5


def generate_quiz(*, owner, entry, count, types, difficulty):
    if entry.topic.owner_id != owner.pk or entry.deleted_at or entry.topic.deleted_at:
        raise ValidationError('Choose a live note you own.')
    if type(count) is not int or not 1 <= count <= 20:
        raise ValidationError('Choose between 1 and 20 questions.')
    if count > max_questions(owner):
        raise ValidationError('The requested count exceeds your configured quiz question limit.')
    if not types or any(kind not in {'mc', 'open'} for kind in types):
        raise ValidationError('Choose at least one question type.')
    source = f'{entry.display_title}\n\n{entry.body_markdown}'[:12000]
    source_hash = hashlib.sha256(source.encode('utf-8')).hexdigest()
    result = gateway.call(owner, 'quiz', {
        'source': source, 'count': count, 'types': list(dict.fromkeys(types)),
        'difficulty': difficulty,
    })
    if not result.get('ok'):
        raise ValidationError(result.get('error', {}).get('message', 'AI is unavailable, try again.'))
    rows = result['result']['questions']
    if len(rows) != count:
        raise ValidationError('The generated quiz did not match the requested question count. Try again.')
    try:
        current = Entry.objects.select_related('topic').get(
            pk=entry.pk, topic__owner=owner, deleted_at__isnull=True,
            topic__deleted_at__isnull=True,
        )
    except Entry.DoesNotExist as exc:
        raise ValidationError('The source note is no longer available.') from exc
    current_source = f'{current.display_title}\n\n{current.body_markdown}'[:12000]
    if hashlib.sha256(current_source.encode('utf-8')).hexdigest() != source_hash:
        raise ValidationError('The source note changed during generation. Try again.')
    entry = current

    with transaction.atomic():
        quiz = Quiz.objects.create(
            owner=owner,
            title=Truncator(f'AI quiz: {entry.display_title}').chars(200),
            topic=entry.topic,
            source=Quiz.Source.AI,
        )
        for position, row in enumerate(rows):
            kind = row['kind']
            if kind not in {'mc', 'open'}:
                raise ValidationError('The generated quiz included an unsupported question type.')
            if kind == 'mc':
                choices = row.get('choices', [])
                if len(choices) < 2 or sum(bool(choice.get('is_correct')) for choice in choices) != 1:
                    raise ValidationError('Each multiple choice question needs exactly one correct answer.')
            else:
                if not row.get('model_answer', '').strip() or not row.get('grading_rubric', '').strip():
                    raise ValidationError('Open questions need a model answer and grading rubric.')
            question = Question.objects.create(
                quiz=quiz, kind=kind, prompt_md=row['prompt_md'],
                explanation_md=row.get('explanation_md', '') or row.get('model_answer', ''),
                grading_rubric=row.get('grading_rubric', ''), position=position,
            )
            if kind == 'mc':
                for choice_position, choice in enumerate(row['choices']):
                    Choice.objects.create(
                        question=question, text=choice['text'],
                        is_correct=choice['is_correct'], position=choice_position,
                    )
        return quiz
