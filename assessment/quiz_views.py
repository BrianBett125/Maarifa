"""Owner-scoped manual quiz and confidence views."""

from functools import wraps
from uuid import UUID, uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.db.models.deletion import ProtectedError
from django.http import Http404, HttpResponse, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_GET, require_POST

from core.config import feature_enabled, has, render_markdown, settings as app_settings
from services.llm.features import capability_enabled
from learning_logs.models import Entry, Topic

from .confidence import record_confidence
from .models import Question, Quiz, QuizAttempt
from .quiz_forms import ConfidenceForm, QuestionForm, QuizForm
from .quiz_service import (
    finalize_attempt,
    max_questions,
    move_question,
    save_answer,
    save_question,
    start_attempt,
)
from .ai_generation import default_quiz_count, generate_quiz
from services.llm import gateway as llm_gateway

GRADE_OPTIONS = (('correct', _('Correct')), ('partial', _('Partially correct')), ('incorrect', _('Incorrect')))


def _required_flag(permission, flag='quizzes'):
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not feature_enabled(flag, user=request.user):
                return HttpResponse(status=404)
            if not has(request.user, permission):
                return HttpResponse(status=404)
            return view(request, *args, **kwargs)
        return wrapped
    return decorate


def _owned_quiz(request, quiz_id):
    return get_object_or_404(Quiz.objects.select_related('topic'), pk=quiz_id, owner=request.user)


def _owned_attempt(request, quiz_id, attempt_id):
    return get_object_or_404(
        QuizAttempt.objects.select_related('quiz'),
        pk=attempt_id, quiz_id=quiz_id, quiz__owner=request.user, user=request.user,
    )


def _vary_hx(response):
    patch_vary_headers(response, ('HX-Request',))
    return response


@login_required
@_required_flag('quiz.view')
@require_GET
def quizzes(request):
    rows = Quiz.objects.filter(owner=request.user).select_related('topic').annotate(
        question_count=Count('questions', distinct=True),
        attempt_count=Count('attempts', filter=Q(attempts__user=request.user), distinct=True),
    ).order_by('title', 'pk')
    return render(request, 'assessment/quizzes.html', {
        'quizzes': rows,
        'create_form': QuizForm(owner=request.user),
        'ai_quizzes_enabled': capability_enabled(request.user, 'quiz', feature_flag='ai_quizzes'),
    })


@login_required
@_required_flag('quiz.manage', flag='ai_quizzes')
@require_POST
def quiz_generate(request, entry_id):
    if not feature_enabled('quizzes', user=request.user) or not capability_enabled(request.user, 'quiz', feature_flag='ai_quizzes'):
        return HttpResponse(status=404)
    entry = get_object_or_404(
        Entry.objects.select_related('topic'), pk=entry_id,
        topic__owner=request.user, topic__deleted_at__isnull=True,
        deleted_at__isnull=True,
    )
    try:
        count = int(request.POST.get('count', default_quiz_count(request.user)))
        types = request.POST.getlist('types')
        difficulty = request.POST.get('difficulty', 'medium')
        if difficulty not in {'easy', 'medium', 'hard'}:
            raise ValidationError(_('Choose a valid difficulty.'))
        quiz = generate_quiz(
            owner=request.user, entry=entry, count=count, types=types,
            difficulty=difficulty,
        )
    except (ValueError, TypeError, ValidationError) as exc:
        error = exc.messages[0] if isinstance(exc, ValidationError) else _('Choose a valid question count.')
        return render(request, 'assessment/ai_quiz_generate.html', {
            'entry': entry, 'error': error,
            'default_count': default_quiz_count(request.user),
        }, status=422)
    messages.success(request, _('AI quiz created. Review the questions before you start.'))
    return redirect('assessment:quiz_edit', quiz_id=quiz.pk)


@login_required
@_required_flag('quiz.manage')
def quiz_create(request):
    if request.method not in {'GET', 'POST'}:
        return HttpResponseNotAllowed(['GET', 'POST'])
    form = QuizForm(request.POST or None, owner=request.user)
    if request.method == 'POST' and form.is_valid():
        quiz = form.save()
        messages.success(request, _('Quiz created. Add your first question.'))
        return redirect('assessment:quiz_edit', quiz_id=quiz.pk)
    return render(request, 'assessment/quiz_form.html', {'form': form, 'quiz': None})


@login_required
@_required_flag('quiz.view')
@require_GET
def quiz_detail(request, quiz_id):
    quiz = _owned_quiz(request, quiz_id)
    questions = quiz.questions.prefetch_related('choices').all()
    for question in questions:
        question.prompt_html = mark_safe(render_markdown(question.prompt_md))
        question.explanation_html = mark_safe(render_markdown(question.explanation_md))
    return render(request, 'assessment/quiz_detail.html', {
        'quiz': quiz,
        'questions': questions,
        'start_token': uuid4(),
        'attempts': QuizAttempt.objects.filter(
            quiz=quiz, user=request.user,
        ).order_by('-started_at')[:10],
    })


@login_required
@_required_flag('quiz.manage')
def quiz_edit(request, quiz_id):
    if request.method not in {'GET', 'POST'}:
        return HttpResponseNotAllowed(['GET', 'POST'])
    quiz = _owned_quiz(request, quiz_id)
    form = QuizForm(request.POST or None, instance=quiz, owner=request.user)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _('Quiz details saved.'))
        return redirect('assessment:quiz_detail', quiz_id=quiz.pk)
    return render(request, 'assessment/quiz_form.html', {'form': form, 'quiz': quiz})


@login_required
@_required_flag('quiz.manage')
@require_POST
def quiz_delete(request, quiz_id):
    quiz = _owned_quiz(request, quiz_id)
    try:
        quiz.delete()
    except ProtectedError:
        messages.error(request, _('Quizzes with attempts cannot be deleted.'))
        return redirect('assessment:quiz_detail', quiz_id=quiz.pk)
    messages.success(request, _('Quiz deleted.'))
    return redirect('assessment:quizzes')


@login_required
@_required_flag('quiz.manage')
def question_create(request, quiz_id):
    if request.method not in {'GET', 'POST'}:
        return HttpResponseNotAllowed(['GET', 'POST'])
    quiz = _owned_quiz(request, quiz_id)
    form = QuestionForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            save_question(quiz, form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, _('Question added.'))
            return redirect('assessment:quiz_edit', quiz_id=quiz.pk)
    return render(request, 'assessment/question_form.html', {
        'quiz': quiz, 'form': form, 'question': None, 'question_limit': max_questions(request.user),
    })


@login_required
@_required_flag('quiz.manage')
def question_edit(request, quiz_id, question_id):
    if request.method not in {'GET', 'POST'}:
        return HttpResponseNotAllowed(['GET', 'POST'])
    quiz = _owned_quiz(request, quiz_id)
    question = get_object_or_404(Question, pk=question_id, quiz=quiz)
    if request.method == 'POST':
        form = QuestionForm(request.POST)
    else:
        choices = list(question.choices.order_by('position', 'pk'))
        correct = next((i for i, choice in enumerate(choices, 1) if choice.is_correct), None)
        form = QuestionForm(initial={
            'kind': question.kind,
            'prompt_md': question.prompt_md,
            'explanation_md': question.explanation_md,
            'choice_options': '\n'.join(choice.text for choice in choices),
            'correct_choice': correct,
        })
    if request.method == 'POST' and form.is_valid():
        try:
            save_question(quiz, form.cleaned_data, question=question)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, _('Question saved.'))
            return redirect('assessment:quiz_edit', quiz_id=quiz.pk)
    return render(request, 'assessment/question_form.html', {
        'quiz': quiz, 'form': form, 'question': question, 'question_limit': max_questions(request.user),
    })


@login_required
@_required_flag('quiz.manage')
@require_POST
def question_delete(request, quiz_id, question_id):
    quiz = _owned_quiz(request, quiz_id)
    question = get_object_or_404(Question, pk=question_id, quiz=quiz)
    question.delete()
    messages.success(request, _('Question removed.'))
    return redirect('assessment:quiz_edit', quiz_id=quiz.pk)


@login_required
@_required_flag('quiz.manage')
@require_POST
def question_move(request, quiz_id, question_id, direction):
    quiz = _owned_quiz(request, quiz_id)
    question = get_object_or_404(Question, pk=question_id, quiz=quiz)
    try:
        moved = move_question(quiz, question, direction)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    else:
        if moved:
            messages.success(request, _('Question order updated.'))
    return redirect('assessment:quiz_edit', quiz_id=quiz.pk)


@login_required
@_required_flag('quiz.view')
@require_POST
def quiz_attempt_start(request, quiz_id):
    quiz = _owned_quiz(request, quiz_id)
    try:
        token = UUID(request.POST.get('start_token', ''))
        attempt = start_attempt(quiz, request.user, token)
    except (ValueError, TypeError, ValidationError) as exc:
        if isinstance(exc, ValidationError):
            messages.error(request, exc.messages[0])
        else:
            messages.error(request, _('Start the quiz from its page and try again.'))
        return redirect('assessment:quiz_detail', quiz_id=quiz.pk)
    return redirect('assessment:quiz_take', quiz_id=quiz.pk, attempt_id=attempt.pk)


def _attempt_question(attempt, step):
    try:
        step = int(step)
    except (TypeError, ValueError):
        raise Http404
    questions = attempt.answers.get('questions', [])
    if not 0 <= step < len(questions):
        raise Http404
    question = questions[step]
    responses = attempt.answers.get('responses', {})
    return step, question, responses.get(str(question['id']), {})


def _question_context(attempt, step):
    step, snapshot, response = _attempt_question(attempt, step)
    # Do not place answer-key fields in the template context before submission.
    question = {
        'id': snapshot['id'],
        'kind': snapshot['kind'],
        'prompt_html': mark_safe(render_markdown(snapshot['prompt_md'])),
        'choices': [{'id': row['id'], 'text': row['text']} for row in snapshot['choices']],
        'response': response,
        'step': step,
        'total': attempt.question_count,
        'attempt': attempt,
    }
    return question


def _first_unanswered_step(attempt):
    snapshots = attempt.answers.get('questions', [])
    responses = attempt.answers.get('responses', {})
    for step, question in enumerate(snapshots):
        if str(question['id']) not in responses:
            return step
    return None


@login_required
@_required_flag('quiz.view')
@require_GET
def quiz_take(request, quiz_id, attempt_id):
    attempt = _owned_attempt(request, quiz_id, attempt_id)
    if attempt.finished_at:
        return redirect('assessment:quiz_result', quiz_id=quiz_id, attempt_id=attempt_id)
    question = _question_context(attempt, request.GET.get('step', 0))
    template = 'assessment/fragments/_quiz_question.html' if request.headers.get('HX-Request') == 'true' else 'assessment/quiz_take.html'
    return _vary_hx(render(request, template, {'quiz': attempt.quiz, 'attempt': attempt, 'question': question}))


@login_required
@_required_flag('quiz.view')
@require_POST
def quiz_answer(request, quiz_id, attempt_id, question_id):
    attempt = _owned_attempt(request, quiz_id, attempt_id)
    try:
        step, snapshot, _response = _attempt_question(attempt, request.POST.get('step', 0))
        if snapshot['id'] != question_id:
            raise ValidationError(_('This answer does not match the displayed question.'))
        if snapshot['kind'] == Question.Kind.MULTIPLE_CHOICE:
            raw_choice = request.POST.get('choice_id', '')
            if not raw_choice.isdecimal():
                raise ValidationError(_('Choose one of the listed answers.'))
            save_answer(
                user=request.user, attempt_id=attempt.pk, question_id=question_id,
                choice_id=int(raw_choice),
            )
        else:
            save_answer(
                user=request.user, attempt_id=attempt.pk, question_id=question_id,
                response_text=request.POST.get('response_text', ''),
            )
    except ValidationError as exc:
        question = _question_context(attempt, request.POST.get('step', 0))
        question['errors'] = exc.messages
        template = 'assessment/fragments/_quiz_question.html' if request.headers.get('HX-Request') == 'true' else 'assessment/quiz_take.html'
        return _vary_hx(render(request, template, {'quiz': attempt.quiz, 'attempt': attempt, 'question': question}, status=422))
    next_step = step + 1
    if next_step < attempt.question_count:
        if request.headers.get('HX-Request') == 'true':
            return _vary_hx(render(request, 'assessment/fragments/_quiz_question.html', {
                'quiz': attempt.quiz, 'attempt': attempt,
                'question': _question_context(attempt, next_step),
            }))
        return redirect(f'{reverse("assessment:quiz_take", args=[quiz_id, attempt_id])}?step={next_step}')
    if request.headers.get('HX-Request') == 'true':
        return _vary_hx(_unfinished_result_response(request, attempt))
    return redirect('assessment:quiz_result', quiz_id=quiz_id, attempt_id=attempt_id)


def _result_questions(attempt, *, reveal_answers):
    responses = attempt.answers.get('responses', {})
    items = []
    for snapshot in attempt.answers.get('questions', []):
        question_id = str(snapshot['id'])
        response = responses.get(question_id, {})
        items.append({
            'id': snapshot['id'],
            'kind': snapshot['kind'],
            'prompt_html': mark_safe(render_markdown(snapshot['prompt_md'])),
            'explanation_html': mark_safe(render_markdown(
                snapshot['explanation_md']
                if reveal_answers or snapshot['kind'] == Question.Kind.OPEN else ''
            )),
            'choices': [
                {
                    'text': choice['text'],
                    'correct': choice['correct'] if reveal_answers else None,
                    'selected': response.get('choice_id') == choice['id'],
                }
                for choice in snapshot['choices']
            ],
            'response_text': response.get('text', ''),
            'self_grade': response.get('self_grade', ''),
            'ai_grade': response.get('ai_grade', ''),
            'ai_feedback': response.get('ai_feedback', ''),
            'reveal_answers': reveal_answers,
        })
    return items


def _unfinished_result_response(request, attempt, *, errors=None):
    return render(request, 'assessment/fragments/_quiz_finalize.html', {
        'quiz': attempt.quiz,
        'attempt': attempt,
        'questions': _result_questions(attempt, reveal_answers=False),
        'errors': errors or [],
        'grade_options': GRADE_OPTIONS,
        'ai_grading': attempt.quiz.source == Quiz.Source.AI,
    })


@login_required
@_required_flag('quiz.view')
@require_GET
def quiz_result(request, quiz_id, attempt_id):
    attempt = _owned_attempt(request, quiz_id, attempt_id)
    if not attempt.finished_at:
        unanswered_step = _first_unanswered_step(attempt)
        if unanswered_step is not None:
            return redirect(
                f'{reverse("assessment:quiz_take", args=[quiz_id, attempt_id])}?step={unanswered_step}'
            )
        return render(request, 'assessment/quiz_result.html', {
            'quiz': attempt.quiz,
            'attempt': attempt,
            'questions': _result_questions(attempt, reveal_answers=False),
            'open_questions': [
                q for q in attempt.answers.get('questions', [])
                if q['kind'] == Question.Kind.OPEN
            ],
            'grade_options': GRADE_OPTIONS,
            'ai_grading': attempt.quiz.source == Quiz.Source.AI,
        })
    return render(request, 'assessment/quiz_result.html', {
        'quiz': attempt.quiz,
        'attempt': attempt,
        'questions': _result_questions(attempt, reveal_answers=True),
        'open_questions': [],
    })


@login_required
@_required_flag('quiz.view')
@require_POST
def quiz_submit(request, quiz_id, attempt_id):
    attempt = _owned_attempt(request, quiz_id, attempt_id)
    question_snapshots = attempt.answers.get('questions', [])
    grades = {
        str(question['id']): request.POST.get(f'grade_{question["id"]}', '')
        for question in question_snapshots
        if question['kind'] == Question.Kind.OPEN
    }
    ai_grades = {}
    if attempt.quiz.source == Quiz.Source.AI:
        responses = attempt.answers.get('responses', {})
        open_questions = [
            question for question in question_snapshots
            if question['kind'] == Question.Kind.OPEN
        ]
        if open_questions:
            try:
                context_limit = int(app_settings.get(
                    'ai.context_max_chars', scope=request.user, default=12_000,
                ))
            except (TypeError, ValueError, OverflowError):
                context_limit = 12_000
            per_field_limit = max(64, min(4_000, (max(256, context_limit) // len(open_questions) - 128) // 3))
            result = llm_gateway.call(request.user, 'grade', {
                'items': [{
                    'prompt': question['prompt_md'][:per_field_limit],
                    'rubric': question.get('grading_rubric', '')[:per_field_limit],
                    'answer': responses.get(str(question['id']), {}).get('text', '')[:per_field_limit],
                } for question in open_questions],
            })
            if not result.get('ok'):
                message = result.get('error', {}).get('message', _('AI grading is unavailable. Try again.'))
                attempt.refresh_from_db()
                if request.headers.get('HX-Request') == 'true':
                    return _vary_hx(_unfinished_result_response(request, attempt, errors=[message]))
                return render(request, 'assessment/quiz_result.html', {
                    'quiz': attempt.quiz, 'attempt': attempt,
                    'questions': _result_questions(attempt, reveal_answers=False),
                    'open_questions': [q for q in question_snapshots if q['kind'] == Question.Kind.OPEN],
                    'grade_options': GRADE_OPTIONS, 'errors': [message], 'ai_grading': True,
                }, status=503)
            ai_grades.update({
                str(question['id']): grade
                for question, grade in zip(open_questions, result['result']['grades'], strict=True)
            })
        grades = {}
    try:
        finalize_attempt(user=request.user, attempt_id=attempt.pk, open_grades=grades, ai_grades=ai_grades)
    except ValidationError as exc:
        attempt.refresh_from_db()
        if request.headers.get('HX-Request') == 'true':
            return _vary_hx(_unfinished_result_response(request, attempt, errors=exc.messages))
        return render(request, 'assessment/quiz_result.html', {
            'quiz': attempt.quiz,
            'attempt': attempt,
            'questions': _result_questions(attempt, reveal_answers=False),
            'open_questions': [
                q for q in attempt.answers.get('questions', [])
                if q['kind'] == Question.Kind.OPEN
            ],
            'grade_options': GRADE_OPTIONS,
            'errors': exc.messages,
            'ai_grading': attempt.quiz.source == Quiz.Source.AI,
        }, status=422)
    if request.headers.get('HX-Request') == 'true':
        attempt.refresh_from_db()
        return _vary_hx(render(request, 'assessment/fragments/_quiz_completed.html', {
            'quiz': attempt.quiz,
            'attempt': attempt,
            'questions': _result_questions(attempt, reveal_answers=True),
        }))
    return redirect('assessment:quiz_result', quiz_id=quiz_id, attempt_id=attempt_id)


@login_required
@_required_flag('self_assessment.manage', flag='self_assessment')
@require_POST
def assess(request, kind, object_id):
    form = ConfidenceForm(request.POST)
    if not form.is_valid():
        return HttpResponse(_('Choose a confidence rating from 1 to 5.'), status=400)
    try:
        record_confidence(
            user=request.user,
            kind=kind,
            object_id=object_id,
            confidence=form.cleaned_data['confidence'],
            token=form.cleaned_data['token'],
        )
    except (Topic.DoesNotExist, Entry.DoesNotExist):
        raise Http404
    except ValidationError as exc:
        return HttpResponse(exc.messages[0], status=400)
    target_topic_id = object_id if kind == 'topic' else Entry.objects.filter(
        pk=object_id, topic__owner=request.user,
    ).values_list('topic_id', flat=True).first()
    if target_topic_id is None:
        raise Http404
    messages.success(request, _('Confidence rating saved.'))
    return redirect('learning_logs:topic', topic_id=target_topic_id)
