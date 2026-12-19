from datetime import timedelta

import pytest
from django.utils import timezone
from django.core.cache import cache

from analytics.models import LearningEvent
from core.models import FeatureFlag
from productivity.models import CalendarLink, Task
from productivity.services import create_task, start_pomodoro, stop_pomodoro, sweep_abandoned_pomodoros, transition_task

pytestmark = pytest.mark.django_db


def test_task_uses_workflow_and_owner_scope(client, user, productivity_enabled):
    other = type(user).objects.create_user(username='other-user', password='secret')
    task = create_task(user=user, title='Read chapter')
    assert task.workflow_state.name == 'Todo'
    task = transition_task(user=user, task_id=task.pk, to_state='Doing')
    assert task.workflow_state.name == 'Doing'
    with pytest.raises(Task.DoesNotExist):
        transition_task(user=other, task_id=task.pk, to_state='Done')
    client.force_login(other)
    assert client.post(f'/tasks/{task.pk}/transition/', {'to_state': 'Done'}).status_code == 404


def test_task_flag_is_dark_by_default(client, user, db):
    FeatureFlag.objects.update_or_create(key='tasks', defaults={'enabled': False, 'rollout': {}})
    cache.clear()
    client.force_login(user)
    assert client.get('/tasks/').status_code == 404


def test_calendar_token_hash_regeneration_and_feed(client, user, productivity_enabled):
    from paths.models import Roadmap, Module, Lesson, StudySchedule, ScheduleItem
    from analytics.models import Goal
    roadmap = Roadmap.objects.create(owner=user, title='Course')
    module = Module.objects.create(roadmap=roadmap, title='Module', position=1)
    lesson = Lesson.objects.create(module=module, title='Due lesson', position=1, due_date=timezone.localdate()+timedelta(days=2))
    schedule = StudySchedule.objects.create(user=user, roadmap=roadmap)
    ScheduleItem.objects.create(schedule=schedule, lesson=lesson, planned_date=timezone.localdate()+timedelta(days=1))
    Goal.objects.create(user=user, metric='minutes', target=30, period='daily')
    token = CalendarLink.issue(user)
    link = CalendarLink.objects.get(user=user, revoked_at__isnull=True)
    assert token not in link.token_hash
    client.force_login(user)
    response = client.get(f'/calendar/{token}.ics')
    assert response.status_code == 200
    assert response['Content-Type'].startswith('text/calendar')
    feed = response.content.decode()
    assert 'SUMMARY:Due lesson' in feed
    assert 'SUMMARY:Minutes goal: 30' in feed
    assert 'DTEND;VALUE=DATE:' in feed
    assert 'schedule-' in feed
    replacement = CalendarLink.issue(user)
    assert client.get(f'/calendar/{token}.ics').status_code == 404
    assert client.get(f'/calendar/{replacement}.ics').status_code == 200


def test_ical_escaping_and_utf8_folding():
    from productivity.views import _ical_escape, _ical_line
    assert _ical_escape('A,B;C\\D\nE') == 'A\\,B\\;C\\\\D\\nE'
    folded = _ical_line('SUMMARY:' + 'é' * 80)
    assert all(len(part.encode()) <= 75 for part in folded.split('\r\n'))


def test_pomodoro_records_server_duration_and_event(user, productivity_enabled):
    now = timezone.now()
    session = start_pomodoro(user, now=now)
    stopped = stop_pomodoro(user, now=now + timedelta(minutes=25), completed=True)
    assert stopped.pk == session.pk and stopped.completed
    study = stopped.study_session
    assert study.duration_s == 25 * 60
    event = LearningEvent.objects.get(user=user, kind=LearningEvent.STUDY_SESSION)
    assert event.duration_s == 25 * 60


def test_abandoned_session_sweeps_and_caps_duration(user, productivity_enabled):
    now = timezone.now()
    session = start_pomodoro(user, now=now - timedelta(minutes=140))
    assert sweep_abandoned_pomodoros(now=now) == 1
    session.refresh_from_db()
    assert session.ended_at == session.started_at + timedelta(minutes=120)
    assert session.study_session.duration_s == 120 * 60


def test_only_one_active_pomodoro_is_returned(user, productivity_enabled):
    first = start_pomodoro(user)
    assert start_pomodoro(user).pk == first.pk


def test_task_crud_routes_are_owner_scoped(client, user, productivity_enabled):
    client.force_login(user)
    response = client.post('/tasks/', {'title': 'First draft', 'notes': 'Outline'}, follow=True)
    assert response.status_code == 200
    task = Task.objects.get(user=user)
    assert task.notes == 'Outline'
    assert client.post(f'/tasks/{task.pk}/edit/', {'title': 'Revised', 'notes': '', 'due_at': ''}).status_code == 302
    task.refresh_from_db()
    assert task.title == 'Revised'
    other = type(user).objects.create_user(username='task-outsider')
    client.force_login(other)
    assert client.post(f'/tasks/{task.pk}/delete/').status_code == 404
    client.force_login(user)
    assert client.post(f'/tasks/{task.pk}/delete/').status_code == 302
    assert not Task.objects.filter(pk=task.pk).exists()


def test_pomodoro_routes_preserve_server_state(client, user, productivity_enabled):
    client.force_login(user)
    started = client.post('/pomodoro/start/')
    assert started.status_code == 302
    assert started.url == '/pomodoro/focus/'
    assert 'data-ends' in client.get('/pomodoro/focus/').content.decode()
    assert client.get('/pomodoro/').status_code == 200
    stopped = client.post('/pomodoro/stop/', {'completed': 'false'}, HTTP_HX_REQUEST='true')
    assert stopped.status_code == 200
    assert 'Ready for a focus session?' in stopped.content.decode()


def test_calendar_settings_shows_new_token_once_and_replaces_old(client, user, productivity_enabled):
    client.force_login(user)
    assert client.get('/settings/calendar/').status_code == 200
    assert client.post('/settings/calendar/regenerate/').status_code == 302
    first = client.get('/settings/calendar/')
    first_url = first.context['feed_url']
    assert first_url.startswith('http://testserver/calendar/')
    token = first_url.split('/calendar/', 1)[1].removesuffix('.ics')
    assert token not in CalendarLink.objects.get(user=user, revoked_at__isnull=True).token_hash
    assert client.get('/settings/calendar/').context['feed_url'] is None
    assert client.post('/settings/calendar/regenerate/').status_code == 302
    assert client.get(f'/calendar/{token}.ics').status_code == 404


def test_calendar_feed_path_is_redacted_in_request_logs():
    from core.observability_middleware import _logged_path
    assert _logged_path('/calendar/private-secret.ics') == '/calendar/[redacted].ics'
    assert _logged_path('/settings/calendar/') == '/settings/calendar/'


def test_calendar_link_enforces_a_single_active_token(user):
    CalendarLink.objects.create(user=user, token_hash='a' * 64)
    from django.db import IntegrityError
    with pytest.raises(IntegrityError):
        CalendarLink.objects.create(user=user, token_hash='b' * 64)


def test_pomodoro_pause_intervals_survive_and_exclude_paused_time(user, productivity_enabled):
    now = timezone.now()
    session = start_pomodoro(user, now=now)
    from productivity.services import pause_pomodoro, resume_pomodoro
    paused_session = pause_pomodoro(user, now=now + timedelta(minutes=10))
    assert paused_session.elapsed_s == 10 * 60
    assert paused_session.paused_at == now + timedelta(minutes=10)
    resumed_session = resume_pomodoro(user, now=now + timedelta(minutes=20))
    assert resumed_session.pk == session.pk
    assert resumed_session.paused_at is None
    stopped = stop_pomodoro(user, now=now + timedelta(minutes=35), completed=True)
    assert stopped.elapsed_s == 25 * 60
    assert stopped.completed is True
    assert stopped.study_session.duration_s == 25 * 60


def test_paused_pomodoro_state_is_restored_after_reload(client, user, productivity_enabled):
    now = timezone.now()
    start_pomodoro(user, now=now)
    from productivity.services import pause_pomodoro
    pause_pomodoro(user, now=now + timedelta(minutes=5))
    client.force_login(user)
    page = client.get('/pomodoro/focus/').content.decode()
    state = client.get('/pomodoro/').content.decode()
    assert 'Focus session paused' in page
    assert 'Resume focus' in state
