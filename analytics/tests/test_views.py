from uuid import uuid4

import pytest
from django.urls import reverse

from core.models import Setting
from core.values import ScopeType, ValueType
from learning_logs.models import Entry, Topic

from analytics.models import LearningEvent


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
