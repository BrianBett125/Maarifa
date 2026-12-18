from uuid import uuid4

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import Setting
from core.values import ScopeType, ValueType
from learning_logs.models import Entry, Topic

from analytics.models import Goal, LearningEvent, Milestone
from core.models import FeatureFlag
from assessment.models import Card, Deck, ReviewLog, ReviewSession


pytestmark = pytest.mark.django_db


def test_topic_page_enables_tracking_only_for_opted_in_user(client, user):
    topic = Topic.objects.create(owner=user, text='Tracked topic')
    entry = Entry.objects.create(topic=topic, body_markdown='A note.')
    client.force_login(user)

    response = client.get(reverse('learning_logs:topic', args=[topic.pk]))
    html = response.content.decode()
    assert response.status_code == 200
    assert f'data-analytics-entry="{entry.pk}"' in html
    assert 'data-analytics-beacon-url="/analytics/beacon/"' in html

    Setting.objects.update_or_create(
        key='analytics.enabled',
        scope_type=ScopeType.USER,
        scope_id=user.pk,
        defaults={'value': False, 'value_type': ValueType.BOOL, 'updated_by': user},
    )
    disabled = client.get(reverse('learning_logs:topic', args=[topic.pk]))
    assert f'data-analytics-entry="{entry.pk}"' not in disabled.content.decode()


def test_retention_fragments_are_authenticated_feature_gated_and_owner_scoped(client, user):
    from django.contrib.auth.models import User

    own_deck = Deck.objects.create(owner=user, name='Own')
    other = User.objects.create_user('retention-view-other', password='pass-12345')
    foreign_deck = Deck.objects.create(owner=other, name='Private')
    client.force_login(user)
    url = reverse('analytics:retention')
    assert client.get(url).status_code == 404
    FeatureFlag.objects.update_or_create(key='flashcards', defaults={'enabled': True, 'rollout': {}})
    assert client.get(url).status_code == 200
    assert client.get(url, {'scope': 'deck', 'scope_id': foreign_deck.pk}).status_code == 404
    assert client.get(url, {'scope': 'deck', 'scope_id': own_deck.pk}).status_code == 200
    assert client.get(url, {'scope': 'unknown'}).status_code == 400


def test_dashboard_includes_retention_and_weak_topic_panels_when_flashcards_enabled(client, user):
    FeatureFlag.objects.update_or_create(key='dashboard', defaults={'enabled': True, 'rollout': {}})
    FeatureFlag.objects.update_or_create(key='flashcards', defaults={'enabled': True, 'rollout': {}})
    client.force_login(user)
    response = client.get(reverse('dashboard:dashboard'))
    html = response.content.decode()
    assert response.status_code == 200
    assert 'Observed review retention' in html
    assert 'Weakest topics' in html


def test_weak_topics_fragment_uses_only_owned_topic_retention(client, user):
    from django.contrib.auth.models import User

    topic = Topic.objects.create(owner=user, text='Owned topic')
    foreign = User.objects.create_user('weak-topic-other', password='pass-12345')
    Topic.objects.create(owner=foreign, text='Private topic')
    FeatureFlag.objects.update_or_create(key='flashcards', defaults={'enabled': True, 'rollout': {}})
    session = ReviewSession.objects.create(owner=user, finished_at=timezone.now())
    deck = Deck.objects.create(owner=user, name='Topic deck', topic=topic)
    card = Card.objects.create(deck=deck, front_md='Q', back_md='A')
    ReviewLog.objects.create(
        session=session, card=card, token=uuid4(), grade=ReviewLog.Grade.AGAIN,
        reviewed_at=timezone.now(), ease_before='2.50', ease_after='2.30',
        state_before='review', state_after='learning',
    )
    from analytics.retention import rebuild_retention
    rebuild_retention(user)
    client.force_login(user)
    response = client.get(reverse('analytics:weak_topics'))
    assert response.status_code == 200
    assert 'Owned topic' in response.content.decode()
    assert 'Private topic' not in response.content.decode()


def test_beacon_accepts_owned_open_and_duration_events(client, user):
    topic = Topic.objects.create(owner=user, text='Study topic')
    entry = Entry.objects.create(topic=topic, body_markdown='A note.')
    client.force_login(user)

    opened_id = uuid4()
    opened = client.post(reverse('analytics:beacon'), {
        'kind': LearningEvent.ENTRY_OPENED,
        'entry_id': entry.pk,
        'event_id': str(opened_id),
    })
    study = client.post(reverse('analytics:beacon'), {
        'kind': LearningEvent.STUDY_TIME,
        'entry_id': entry.pk,
        'event_id': str(uuid4()),
        'duration_s': '6000',
    })

    assert opened.status_code == 204
    assert study.status_code == 204
    assert LearningEvent.objects.filter(user=user).count() == 2
    duration_event = LearningEvent.objects.get(kind=LearningEvent.STUDY_TIME)
    assert duration_event.duration_s == 1800
    assert duration_event.content_object == entry

    retry = client.post(reverse('analytics:beacon'), {
        'kind': LearningEvent.ENTRY_OPENED,
        'entry_id': entry.pk,
        'event_id': str(opened_id),
    })
    assert retry.status_code == 204
    assert LearningEvent.objects.filter(user=user, event_id=opened_id).count() == 1


def test_beacon_rejects_invalid_and_cross_owner_payloads(client, user):
    from django.contrib.auth.models import User

    other = User.objects.create_user(username='analytics-beacon-other', password='pass-12345')
    topic = Topic.objects.create(owner=other, text='Private')
    entry = Entry.objects.create(topic=topic, body_markdown='Private note')
    client.force_login(user)

    invalid = client.post(reverse('analytics:beacon'), {
        'kind': 'entry.edited', 'entry_id': entry.pk, 'event_id': str(uuid4()),
    })
    foreign = client.post(reverse('analytics:beacon'), {
        'kind': LearningEvent.ENTRY_OPENED, 'entry_id': entry.pk, 'event_id': str(uuid4()),
    })
    malformed = client.post(reverse('analytics:beacon'), {
        'kind': LearningEvent.STUDY_TIME, 'entry_id': entry.pk,
        'event_id': 'not-a-uuid', 'duration_s': '30',
    })

    assert invalid.status_code == 400
    assert foreign.status_code == 404
    assert malformed.status_code == 400
    assert not LearningEvent.objects.filter(user=user).exists()


def test_beacon_rejects_bad_durations_and_missing_access(client, user, monkeypatch):
    topic = Topic.objects.create(owner=user, text='Duration validation')
    entry = Entry.objects.create(topic=topic, body_markdown='A note.')
    client.force_login(user)
    malformed = client.post(reverse('analytics:beacon'), {
        'kind': LearningEvent.STUDY_TIME, 'entry_id': entry.pk,
        'event_id': str(uuid4()), 'duration_s': 'not-a-number',
    })
    negative = client.post(reverse('analytics:beacon'), {
        'kind': LearningEvent.STUDY_TIME, 'entry_id': entry.pk,
        'event_id': str(uuid4()), 'duration_s': '-1',
    })
    opened_with_duration = client.post(reverse('analytics:beacon'), {
        'kind': LearningEvent.ENTRY_OPENED, 'entry_id': entry.pk,
        'event_id': str(uuid4()), 'duration_s': '30',
    })
    monkeypatch.setattr('analytics.views.has', lambda *_args: False)
    denied = client.post(reverse('analytics:beacon'), {
        'kind': LearningEvent.ENTRY_OPENED, 'entry_id': entry.pk,
        'event_id': str(uuid4()),
    })

    assert [response.status_code for response in (
        malformed, negative, opened_with_duration, denied
    )] == [400, 400, 400, 404]


def test_beacon_rate_limit_and_tracking_preference(client, user, monkeypatch):
    monkeypatch.setattr('analytics.views._within_beacon_limit', lambda _user: False)
    client.force_login(user)
    response = client.post(reverse('analytics:beacon'), {
        'kind': LearningEvent.ENTRY_OPENED,
        'entry_id': 1,
        'event_id': str(uuid4()),
    })
    assert response.status_code == 429

    monkeypatch.setattr('analytics.views._within_beacon_limit', lambda _user: True)
    invalid = client.post(reverse('analytics:set_tracking'), {'enabled': 'maybe'})
    assert invalid.status_code == 422
    disabled = client.post(reverse('analytics:set_tracking'), {'enabled': 'false'})
    assert disabled.status_code == 302
    setting = Setting.objects.get(
        key='analytics.enabled', scope_type=ScopeType.USER, scope_id=user.pk
    )
    assert setting.value is False
    assert LearningEvent.objects.count() == 0


def test_tracking_pref_defaults_on_and_settings_form_explains_collection(client, user):
    client.force_login(user)
    response = client.get(reverse('core:settings'))
    html = response.content.decode()
    assert response.status_code == 200
    assert 'Track my learning activity' in html
    assert 'Search terms and note text are never stored' in html
    assert 'name="enabled" value="true" checked' in html


def test_goal_routes_create_validate_toggle_and_delete_goals(client, user):
    FeatureFlag.objects.update_or_create(
        key='goals', defaults={'enabled': True, 'rollout': {}}
    )
    client.force_login(user)
    url = reverse('analytics:goals')
    initial_goal_ids = set(Goal.objects.filter(user=user).values_list('pk', flat=True))
    invalid = client.post(url, {'metric': 'minutes', 'target': 0, 'period': 'daily'})
    assert invalid.status_code == 200
    assert set(Goal.objects.filter(user=user).values_list('pk', flat=True)) == initial_goal_ids
    created = client.post(url, {'metric': 'minutes', 'target': 30, 'period': 'daily'})
    goal = Goal.objects.filter(user=user).exclude(pk__in=initial_goal_ids).get()
    assert created.status_code == 302
    assert client.post(reverse('analytics:goal_toggle', args=[goal.pk])).status_code == 302
    goal.refresh_from_db()
    assert goal.active is False
    assert client.post(reverse('analytics:goal_delete', args=[goal.pk])).status_code == 302
    assert not Goal.objects.filter(pk=goal.pk).exists()


def test_dashboard_and_milestone_feature_flags_and_htmx_response(client, user):
    dashboard_flag, _ = FeatureFlag.objects.update_or_create(
        key='dashboard', defaults={'enabled': False, 'rollout': {}}
    )
    client.force_login(user)
    dashboard_url = reverse('dashboard:dashboard')
    assert client.get(dashboard_url).status_code == 404
    dashboard_flag.enabled = True
    dashboard_flag.save()
    response = client.get(dashboard_url, {'period': 'not-a-period'}, HTTP_HX_REQUEST='true')
    assert response.status_code == 200
    assert 'HX-Request' in response.headers['Vary']

    FeatureFlag.objects.update_or_create(
        key='streaks', defaults={'enabled': True, 'rollout': {}}
    )
    milestone = Milestone.objects.create(user=user, kind='streak_days', value=7)
    response = client.post(
        reverse('analytics:milestone_seen', args=[milestone.pk]),
        HTTP_HX_REQUEST='true',
    )
    assert response.status_code == 204
    assert response.headers['HX-Trigger'] == f'{{"milestone-seen": {{"id": {milestone.pk}}}}}'
    milestone.refresh_from_db()
    assert milestone.seen
