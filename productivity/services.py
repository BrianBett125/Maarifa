from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.contrib.auth import get_user_model
from django.utils import timezone

from analytics.events import record_event
from analytics.models import LearningEvent, StudySession
from core.config import settings, transition, workflow_for
from .models import PomodoroSession, Task



def task_transitions(task):
    machine = workflow_for('task')
    state = task.workflow_state.name if task.workflow_state_id else machine.initial.name
    return machine.out_edges(state)


@transaction.atomic
def start_pomodoro(user, *, now=None):
    now = now or timezone.now()
    get_user_model().objects.select_for_update().get(pk=user.pk)
    active = PomodoroSession.objects.select_for_update().filter(user=user, ended_at__isnull=True).first()
    if active:
        return active
    study = StudySession.objects.create(user=user, started_at=now)
    return PomodoroSession.objects.create(user=user, study_session=study, started_at=now, resumed_at=now)


@transaction.atomic
def pause_pomodoro(user, *, now=None):
    now = now or timezone.now()
    get_user_model().objects.select_for_update().get(pk=user.pk)
    active = PomodoroSession.objects.select_for_update().filter(user=user, ended_at__isnull=True).first()
    if active is None or active.paused_at is not None:
        return active
    maximum = max(1, int(settings.get('pomodoro.max_minutes', scope=user, default=120)))
    wall_end = active.started_at + timedelta(minutes=maximum)
    paused_at = min(now, wall_end)
    elapsed = max(0, int((paused_at - active.resumed_at).total_seconds()))
    active.elapsed_s = min(maximum * 60, active.elapsed_s + elapsed)
    active.paused_at = paused_at
    active.save(update_fields=['elapsed_s', 'paused_at'])
    return active


@transaction.atomic
def resume_pomodoro(user, *, now=None):
    now = now or timezone.now()
    get_user_model().objects.select_for_update().get(pk=user.pk)
    active = PomodoroSession.objects.select_for_update().filter(user=user, ended_at__isnull=True).first()
    if active is None:
        return None
    maximum = max(1, int(settings.get('pomodoro.max_minutes', scope=user, default=120)))
    if now >= active.started_at + timedelta(minutes=maximum):
        return stop_pomodoro(user, now=now)
    if active.paused_at is None:
        return active
    active.resumed_at = now
    active.paused_at = None
    active.save(update_fields=['resumed_at', 'paused_at'])
    return active


@transaction.atomic
def stop_pomodoro(user, *, now=None, completed=False):
    now = now or timezone.now()
    get_user_model().objects.select_for_update().get(pk=user.pk)
    active = PomodoroSession.objects.select_for_update().filter(user=user, ended_at__isnull=True).first()
    if not active:
        return None
    maximum = max(1, int(settings.get('pomodoro.max_minutes', scope=user, default=120)))
    wall_end = active.started_at + timedelta(minutes=maximum)
    ended = min(now, wall_end)
    running_seconds = 0
    if active.paused_at is None:
        running_end = min(now, wall_end)
        running_seconds = max(0, int((running_end - active.resumed_at).total_seconds()))
    seconds = min(maximum * 60, active.elapsed_s + running_seconds)
    active.ended_at = ended
    focus_minutes = min(maximum, max(1, int(settings.get('pomodoro.default_minutes', scope=user, default=25))))
    active.completed = bool(completed and seconds >= focus_minutes * 60)
    active.elapsed_s = seconds
    active.save(update_fields=['ended_at', 'completed', 'elapsed_s'])
    study = active.study_session
    study.ended_at = ended
    study.duration_s = seconds
    study.save(update_fields=['ended_at', 'duration_s'])
    record_event(user, LearningEvent.STUDY_SESSION, duration_s=seconds, occurred_at=ended)
    return active


def pomodoro_remaining(session, user):
    maximum = max(1, int(settings.get('pomodoro.max_minutes', scope=user, default=120)))
    focus = min(maximum, max(1, int(settings.get('pomodoro.default_minutes', scope=user, default=25))))
    return max(0, focus * 60 - session.elapsed_s)


def pomodoro_ends_at(session, user):
    if session is None or session.paused_at is not None:
        return None
    return session.resumed_at + timedelta(seconds=pomodoro_remaining(session, user))


def sweep_abandoned_pomodoros(*, now=None):
    now = now or timezone.now()
    maximum = max(1, int(settings.get('pomodoro.max_minutes', default=120)))
    ids = list(PomodoroSession.objects.filter(ended_at__isnull=True, started_at__lte=now - timedelta(minutes=maximum)).values_list('user_id', flat=True))
    count = 0
    for user_id in ids:
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.get(pk=user_id)
        if stop_pomodoro(user, now=now):
            count += 1
    return count


@transaction.atomic
def create_task(*, user, title, notes='', due_at=None, source=None, source_id=None):
    task = Task(user=user, title=title.strip(), notes=notes, due_at=due_at, source=source, source_id=source_id)
    task.full_clean()
    task.save()
    try:
        from core.models import WorkflowDefinition
        state = WorkflowDefinition.objects.get(entity='task').states.get(is_initial=True)
        task.workflow_state = state
        task.save(update_fields=['workflow_state'])
    except Exception as exc:
        raise ValidationError('Task workflow is not configured.') from exc
    return task


@transaction.atomic
def transition_task(*, user, task_id, to_state):
    task = Task.objects.select_for_update().filter(pk=task_id, user=user).first()
    if task is None:
        raise Task.DoesNotExist
    transition(task, to_state)
    return task
