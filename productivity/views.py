from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from analytics.models import Goal
from core.config import feature_enabled, settings
from paths.models import Lesson, ScheduleItem
from .forms import TaskForm
from .models import CalendarLink, PomodoroSession, Task
from .services import pause_pomodoro, pomodoro_ends_at, pomodoro_remaining, resume_pomodoro, start_pomodoro, stop_pomodoro, task_transitions, transition_task


def _enabled(flag, user):
    return feature_enabled(flag, user=user)


@login_required
def tasks(request):
    if not _enabled('tasks', request.user):
        return HttpResponse(status=404)
    form = TaskForm(request.POST or None, user=request.user)
    form_error = None
    if request.method == 'POST' and form.is_valid():
        task = form.save()
        try:
            from core.models import WorkflowDefinition
            task.workflow_state = WorkflowDefinition.objects.get(entity='task').states.get(is_initial=True)
            task.save(update_fields=['workflow_state'])
        except Exception as exc:
            task.delete()
            raise ValidationError('Task workflow is not configured.') from exc
        if request.headers.get('HX-Request') == 'true':
            response = render(request, 'productivity/fragments/_task.html', {'task': task, 'transitions': task_transitions(task)})
            response.status_code = 201
            return response
        return redirect('productivity:tasks')
    elif request.method == 'POST':
        form_error = _('Review the task fields and try again.')
    active_session = PomodoroSession.objects.filter(user=request.user, ended_at__isnull=True).first()
    pomodoro_minutes = max(1, int(settings.get('pomodoro.default_minutes', scope=request.user, default=25)))
    task_rows = [
        {'task': task, 'transitions': task_transitions(task)}
        for task in Task.objects.filter(user=request.user).select_related('workflow_state')
    ]
    return render(request, 'productivity/tasks.html', {
        'tasks': task_rows,
        'form': form, 'form_error': form_error,
        'pomodoro_minutes': pomodoro_minutes,
        'pomodoro_enabled': _enabled('pomodoro', request.user),
        'active_session': active_session,
        'ends_at': pomodoro_ends_at(active_session, request.user),
    })


@login_required
def task_edit(request, task_id):
    if not _enabled('tasks', request.user):
        return HttpResponse(status=404)
    task = get_object_or_404(Task, pk=task_id, user=request.user)
    form = TaskForm(request.POST or None, instance=task, user=request.user)
    if request.method == 'POST' and form.is_valid():
        form.save()
        if request.headers.get('HX-Request') == 'true':
            return render(request, 'productivity/fragments/_task.html', {'task': task, 'transitions': task_transitions(task)})
        return redirect('productivity:tasks')
    return render(request, 'productivity/task_edit.html', {'task': task, 'form': form})


@login_required
@require_POST
def task_delete(request, task_id):
    if not _enabled('tasks', request.user):
        return HttpResponse(status=404)
    task = get_object_or_404(Task, pk=task_id, user=request.user)
    task.delete()
    if request.headers.get('HX-Request') == 'true':
        return HttpResponse('')
    return redirect('productivity:tasks')


@login_required
@require_POST
def task_transition(request, task_id):
    if not _enabled('tasks', request.user):
        return HttpResponse(status=404)
    try:
        task = transition_task(user=request.user, task_id=task_id, to_state=request.POST.get('to_state', ''))
    except Task.DoesNotExist:
        return HttpResponse(status=404)
    except Exception as exc:
        return HttpResponse(str(exc), status=422)
    if request.headers.get('HX-Request') == 'true':
        return render(request, 'productivity/fragments/_task.html', {'task': task, 'transitions': task_transitions(task)})
    return redirect('productivity:tasks')


@login_required
def calendar_settings(request):
    if not _enabled('calendar', request.user):
        return HttpResponse(status=404)
    link = CalendarLink.objects.filter(user=request.user, revoked_at__isnull=True).first()
    issued_url = request.session.pop('calendar_issued_url', None)
    return render(request, 'productivity/calendar.html', {'link': link, 'feed_url': issued_url})


@login_required
@require_POST
def calendar_regenerate(request):
    if not _enabled('calendar', request.user):
        return HttpResponse(status=404)
    token = CalendarLink.issue(request.user)
    request.session['calendar_issued_url'] = request.build_absolute_uri(f'/calendar/{token}.ics')
    return redirect('productivity:calendar_settings')


def _ical_escape(value):
    value = ''.join(char for char in str(value) if char in '\n\r\t' or ord(char) >= 32)
    return value.replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\r\n', '\\n').replace('\n', '\\n').replace('\r', '\\n')


def _ical_line(value):
    # RFC 5545 folds at 75 octets including the continuation whitespace.
    data = value.encode('utf-8')
    chunks = []
    continuation = False
    while data:
        limit = 74 if continuation else 75
        cut = min(limit, len(data))
        while cut < len(data) and data[cut] & 0xC0 == 0x80:
            cut -= 1
        chunks.append(data[:cut].decode('utf-8'))
        data = data[cut:]
        continuation = True
    return '\r\n '.join(chunks)


def _date_event(uid, title, day, description=''):
    return [
        'BEGIN:VEVENT', f'UID:{uid}', f'DTSTAMP:{day.strftime("%Y%m%dT000000Z")}',
        f'DTSTART;VALUE=DATE:{day.strftime("%Y%m%d")}', f'DTEND;VALUE=DATE:{(day + timezone.timedelta(days=1)).strftime("%Y%m%d")}', f'SUMMARY:{_ical_escape(title)}',
        *([f'DESCRIPTION:{_ical_escape(description)}'] if description else []), 'END:VEVENT',
    ]


@require_GET
def calendar_feed(request, token):
    digest = CalendarLink.digest(token)
    link = CalendarLink.objects.select_related('user').filter(token_hash=digest, revoked_at__isnull=True).first()
    if link is None or not _enabled('calendar', link.user):
        return HttpResponse(status=404)
    CalendarLink.objects.filter(pk=link.pk).update(last_fetched_at=timezone.now())
    user = link.user
    rows = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Maarifa//Study Calendar//EN', 'CALSCALE:GREGORIAN']
    lessons = Lesson.objects.filter(module__roadmap__owner=user, due_date__isnull=False).select_related('module')
    for lesson in lessons:
        rows += _date_event(f'lesson-{lesson.pk}@maarifa', lesson.title, lesson.due_date, lesson.objective)
    items = ScheduleItem.objects.filter(schedule__user=user, schedule__roadmap__owner=user, lesson__module__roadmap__owner=user, schedule__active=True).select_related('lesson')
    for item in items:
        rows += _date_event(f'schedule-{item.pk}@maarifa', item.lesson.title, item.planned_date)
    # Include a bounded month of upcoming goal windows so subscriptions update promptly.
    today = timezone.localdate()
    for goal in Goal.objects.filter(user=user, active=True):
        for offset in range(31):
            day = today + timezone.timedelta(days=offset)
            if goal.period == 'daily' or day.weekday() == 6:
                rows += _date_event(
                    f'goal-{goal.pk}-{day.isoformat()}@maarifa',
                    _('%(metric)s goal: %(target)s') % {'metric': goal.get_metric_display(), 'target': goal.target},
                    day,
                )
    body = '\r\n'.join(_ical_line(row) for row in rows + ['END:VCALENDAR']) + '\r\n'
    response = HttpResponse(body, content_type='text/calendar; charset=utf-8')
    response['Cache-Control'] = 'no-store, private'
    response['X-Robots-Tag'] = 'noindex, nofollow'
    return response


@login_required
def pomodoro_page(request):
    if not _enabled('pomodoro', request.user):
        return HttpResponse(status=404)
    minutes = max(1, int(settings.get('pomodoro.default_minutes', scope=request.user, default=25)))
    session = PomodoroSession.objects.filter(user=request.user, ended_at__isnull=True).first()
    return render(request, 'productivity/focus.html', {'pomodoro_minutes': minutes, 'active_session': session, 'ends_at': pomodoro_ends_at(session, request.user)})


@login_required
def pomodoro_state(request):
    if not _enabled('pomodoro', request.user):
        return HttpResponse(status=404)
    active = PomodoroSession.objects.filter(user=request.user, ended_at__isnull=True).first()
    target_id = request.GET.get('target_id')
    if target_id not in {'pomodoro', 'pomodoro-popover'}:
        target_id = 'pomodoro'
    return render(request, 'productivity/fragments/_pomodoro_state.html', {
        'target_id': target_id,
        'session': active,
        'ends_at': pomodoro_ends_at(active, request.user),
        'duration': pomodoro_remaining(active, request.user) if active else max(1, int(settings.get('pomodoro.default_minutes', scope=request.user, default=25))) * 60,
    })


@login_required
@require_POST
def pomodoro_start(request):
    if not _enabled('pomodoro', request.user):
        return HttpResponse(status=404)
    session = start_pomodoro(request.user)
    target_id = request.POST.get('target_id')
    if target_id not in {'pomodoro', 'pomodoro-popover'}:
        target_id = 'pomodoro'
    if request.headers.get('HX-Request') != 'true':
        return redirect('productivity:focus')
    response = render(request, 'productivity/fragments/_pomodoro_state.html', {
        'target_id': target_id,
        'session': session,
        'ends_at': pomodoro_ends_at(session, request.user),
        'duration': pomodoro_remaining(session, request.user),
    })
    response['HX-Trigger'] = 'pomodoro-state-changed'
    return response


@login_required
@require_POST
def pomodoro_pause(request):
    if not _enabled('pomodoro', request.user):
        return HttpResponse(status=404)
    session = pause_pomodoro(request.user)
    if session and session.ended_at:
        session = None
    if request.headers.get('HX-Request') != 'true':
        return redirect('productivity:focus')
    target_id = request.POST.get('target_id')
    if target_id not in {'pomodoro', 'pomodoro-popover'}:
        target_id = 'pomodoro'
    response = render(request, 'productivity/fragments/_pomodoro_state.html', {
        'target_id': target_id,
        'session': session,
        'ends_at': pomodoro_ends_at(session, request.user),
        'duration': pomodoro_remaining(session, request.user) if session else 0,
    })
    response['HX-Trigger'] = 'pomodoro-state-changed'
    return response


@login_required
@require_POST
def pomodoro_resume(request):
    if not _enabled('pomodoro', request.user):
        return HttpResponse(status=404)
    session = resume_pomodoro(request.user)
    if session and session.ended_at:
        session = None
    if request.headers.get('HX-Request') != 'true':
        return redirect('productivity:focus')
    target_id = request.POST.get('target_id')
    if target_id not in {'pomodoro', 'pomodoro-popover'}:
        target_id = 'pomodoro'
    default_minutes = max(1, int(settings.get('pomodoro.default_minutes', scope=request.user, default=25)))
    response = render(request, 'productivity/fragments/_pomodoro_state.html', {
        'target_id': target_id,
        'session': session,
        'ends_at': pomodoro_ends_at(session, request.user),
        'duration': pomodoro_remaining(session, request.user) if session else default_minutes * 60,
    })
    response['HX-Trigger'] = 'pomodoro-state-changed'
    return response


@login_required
@require_POST
def pomodoro_stop(request):
    if not _enabled('pomodoro', request.user):
        return HttpResponse(status=404)
    stopped = stop_pomodoro(request.user, completed=request.POST.get('completed') == 'true')
    target_id = request.POST.get('target_id')
    if target_id not in {'pomodoro', 'pomodoro-popover'}:
        target_id = 'pomodoro'
    if request.headers.get('HX-Request') != 'true':
        return redirect('productivity:focus')
    session = PomodoroSession.objects.filter(user=request.user, ended_at__isnull=True).first()
    completed_count = PomodoroSession.objects.filter(user=request.user, completed=True).count()
    is_long_break = bool(stopped and stopped.completed and completed_count % 4 == 0)
    break_key = 'pomodoro.long_break_minutes' if is_long_break else 'pomodoro.break_minutes'
    default_minutes = max(1, int(settings.get('pomodoro.default_minutes', scope=request.user, default=25)))
    response = render(request, 'productivity/fragments/_pomodoro_state.html', {
        'target_id': target_id,
        'session': session,
        'ends_at': pomodoro_ends_at(session, request.user),
        'duration': pomodoro_remaining(session, request.user) if session else default_minutes * 60,
        'just_completed': bool(stopped and stopped.completed),
        'break_minutes': max(1, int(settings.get(break_key, scope=request.user, default=15 if is_long_break else 5))),
    })
    response['HX-Trigger'] = 'pomodoro-state-changed'
    return response
