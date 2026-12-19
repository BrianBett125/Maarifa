from datetime import date, datetime, timedelta, timezone

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from analytics.dashboard import dashboard_data
from analytics.models import DailyAggregate, LearningEvent
from assessment.confidence import record_confidence
from assessment.models import Choice, Question, Quiz
from assessment.quiz_service import finalize_attempt, save_answer, start_attempt
from core.config import workflow_for
from core.models import FeatureFlag
from core.models import WorkflowState
from learning_logs.models import Entry, Topic

pytestmark = pytest.mark.django_db


def enable_dashboard(*, charts=True):
    for key, enabled in [('dashboard', True), ('progress_charts', charts)]:
        FeatureFlag.objects.update_or_create(
            key=key, defaults={'enabled': enabled, 'rollout': {}}
        )


def test_dashboard_is_private_flagged_and_full_or_fragment(client, user):
    topic = Topic.objects.create(owner=user, text='Private topic')
    Entry.objects.create(topic=topic, title='A note', body_markdown='Content')
    LearningEvent.objects.create(user=user, kind=LearningEvent.STUDY_TIME, duration_s=600)
    enable_dashboard()
    url = reverse('dashboard:dashboard')

    assert client.get(url).status_code == 302
    client.force_login(user)
    full = client.get(url)
    assert full.status_code == 200
    assert 'Private topic' in full.content.decode()
    assert DailyAggregate.objects.get(user=user).minutes == 10
    assert 'HX-Request' in full.headers['Vary']

    fragment = client.get(url, {'period': '7'}, HTTP_HX_REQUEST='true')
    assert fragment.status_code == 200
    assert b'<html' not in fragment.content
    assert b'id="dashboard-stats"' in fragment.content
    assert 'HX-Request' in fragment.headers['Vary']

    flag = FeatureFlag.objects.get(key='dashboard')
    flag.enabled = False
    flag.save()
    assert client.get(url).status_code == 404


def test_dashboard_lists_only_owned_open_tasks_when_enabled(client, user):
    from productivity.services import create_task

    enable_dashboard()
    FeatureFlag.objects.update_or_create(
        key='tasks', defaults={'enabled': True, 'rollout': {}},
    )
    create_task(user=user, title='Finish chapter')
    other = User.objects.create_user(username='task-dashboard-other', password='password')
    create_task(user=other, title='Private task')
    client.force_login(user)

    response = client.get(reverse('dashboard:dashboard'))

    assert response.status_code == 200
    assert 'Finish chapter' in response.content.decode()
    assert 'Private task' not in response.content.decode()
    assert 'Todo' in response.content.decode()


def test_dashboard_connects_quiz_misses_and_confidence_to_review_items(client, user):
    from uuid import uuid4

    from core.rbac import assign_owner_role

    enable_dashboard()
    for key in ('quizzes', 'self_assessment'):
        FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': True, 'rollout': {}})
    assign_owner_role(user)
    topic = Topic.objects.create(owner=user, text='Plant cells')
    quiz = Quiz.objects.create(owner=user, topic=topic, title='Cell recall')
    question = Question.objects.create(
        quiz=quiz, kind=Question.Kind.MULTIPLE_CHOICE,
        prompt_md='What forms a plant cell wall?', explanation_md='Cellulose.', position=0,
    )
    wrong = Choice.objects.create(question=question, text='Chitin', position=0)
    Choice.objects.create(question=question, text='Cellulose', is_correct=True, position=1)
    attempt = start_attempt(quiz, user, uuid4())
    save_answer(
        user=user, attempt_id=attempt.pk, question_id=question.pk,
        choice_id=wrong.pk,
    )
    finalize_attempt(user=user, attempt_id=attempt.pk, open_grades={})
    record_confidence(user=user, kind='topic', object_id=topic.pk, confidence=2, token=uuid4())
    client.force_login(user)

    response = client.get(reverse('dashboard:dashboard'))

    assert response.status_code == 200
    assert 'Needs review' in response.content.decode()
    assert '1 missed answers out of 1' in response.content.decode()
    assert 'Confidence rated 2 out of 5' in response.content.decode()


def test_dashboard_aggregate_math_timezone_and_period_fallback(user):
    enable_dashboard()
    # Make the date boundary explicit so no server timezone affects these totals.
    from core.models import Setting
    from core.values import ScopeType, ValueType

    Setting.objects.update_or_create(
        key='ui.timezone', scope_type=ScopeType.USER, scope_id=user.pk,
        defaults={'value': 'Africa/Nairobi', 'value_type': ValueType.STR, 'updated_by': user},
    )
    today = date(2026, 12, 17)
    DailyAggregate.objects.create(user=user, date=today, minutes=20, events=3, entries_written=1)
    DailyAggregate.objects.create(user=user, date=today - timedelta(days=2), minutes=40, events=2, entries_written=2)
    DailyAggregate.objects.create(user=user, date=today - timedelta(days=40), minutes=90, events=1)
    other = User.objects.create_user(username='dashboard-aggregate-other', password='password')
    DailyAggregate.objects.create(user=other, date=today, minutes=1000, events=50)

    data = dashboard_data(user, '999', now=datetime(2026, 12, 17, 8, tzinfo=timezone.utc))
    assert data['period'] == '30'
    assert data['minutes_today'] == 20
    assert data['minutes_week'] == 60
    assert data['minutes_month'] == 60
    assert data['entries_written'] == 3
    assert data['activity_days'] == 2
    assert len(data['weeks']) == 53
    assert sum(len(week) for week in data['weeks']) == 371


def test_topic_progress_tracks_ordered_entry_workflow_and_is_owner_scoped(user):
    enable_dashboard()
    workflow_for('entry')
    mastered = WorkflowState.objects.get(workflow__key='entry', name='Mastered')
    own_topic = Topic.objects.create(owner=user, text='My topic')
    foreign = User.objects.create_user(username='dashboard-other', password='password')
    foreign_topic = Topic.objects.create(owner=foreign, text='Secret topic')
    first = Entry.objects.create(topic=own_topic, title='Draft', body_markdown='x')
    Entry.objects.create(topic=own_topic, title='Also draft', body_markdown='y')
    Entry.objects.create(topic=foreign_topic, title='Foreign', body_markdown='z')

    data = dashboard_data(user, now=datetime(2026, 12, 17, tzinfo=timezone.utc))
    assert len(data['progress']) == 1
    assert data['progress'][0]['topic']['pk'] == own_topic.pk
    assert data['progress'][0]['percent'] == 0
    assert 'Secret topic' not in str(data)

    first.workflow_state = mastered
    first.save()
    updated = dashboard_data(user, now=datetime(2026, 12, 17, tzinfo=timezone.utc))
    assert updated['progress'][0]['percent'] == 50
    assert updated['progress'][0]['dasharray'] == 132


def test_dashboard_service_query_budget_and_no_event_aggregation(user, django_assert_num_queries):
    enable_dashboard()
    workflow_for('entry')  # Warm the declarative workflow cache as the normal request cache does.
    LearningEvent.objects.create(user=user, kind=LearningEvent.ENTRY_OPENED)
    with django_assert_num_queries(4):
        dashboard_data(user, now=datetime(2026, 12, 17, tzinfo=timezone.utc))


def test_chart_flag_keeps_text_data_available(client, user):
    topic = Topic.objects.create(owner=user, text='Accessible topic')
    Entry.objects.create(topic=topic, body_markdown='Note')
    DailyAggregate.objects.create(user=user, date=date(2026, 12, 17), minutes=15, events=1)
    enable_dashboard(charts=False)
    client.force_login(user)

    html = client.get(reverse('dashboard:dashboard')).content.decode()
    assert 'Chart views are currently unavailable' in html
    assert 'Daily activity data' in html
    assert 'mf-heatmap' not in html
