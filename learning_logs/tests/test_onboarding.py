"""G1.8 onboarding state and sample-topic contract."""

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.urls import reverse

from core.models import AuditRecord, FeatureFlag, Role, RoleAssignment, Setting
from core.values import ScopeType
from learning_logs import onboarding
from learning_logs.models import Entry, Topic


def enable_flags(*keys):
    for key in keys:
        FeatureFlag.objects.update_or_create(
            key=key, defaults={'enabled': True, 'rollout': {}}
        )
    cache.clear()


@pytest.mark.django_db
def test_progress_is_derived_from_owned_content_and_search_event():
    user = User.objects.create_user(username='onboarding-progress')
    enable_flags('tags', 'search')

    steps = {step['key']: step for step in onboarding.progress_for(user)}
    assert not any(step['done'] for step in steps.values())

    topic = Topic.objects.create(owner=user, text='Biology')
    steps = {step['key']: step for step in onboarding.progress_for(user)}
    assert steps['topic']['done']
    assert not steps['entry']['done']

    entry = Entry.objects.create(topic=topic, title='Cells', body_markdown='A cell has a membrane.')
    steps = {step['key']: step for step in onboarding.progress_for(user)}
    assert steps['entry']['done']
    assert not steps['tag']['done']

    # Attach through the same contract used by the application.
    from learning_logs.tagging import set_tags

    set_tags(entry, ['science'])
    steps = {step['key']: step for step in onboarding.progress_for(user)}
    assert steps['tag']['done']
    assert not steps['search']['done']

    onboarding.record_search(user)
    steps = {step['key']: step for step in onboarding.progress_for(user)}
    assert steps['search']['done']
    assert AuditRecord.objects.filter(actor=user, action='onboarding.search').exists()
    assert AuditRecord.objects.get(actor=user, action='onboarding.search').after is None


@pytest.mark.django_db
def test_sample_action_creates_one_topic_and_two_template_entries_idempotently():
    user = User.objects.create_user(username='sample-learner')

    topic, created = onboarding.create_sample(user)
    assert created is True
    assert topic.is_sample is True
    assert topic.owner == user
    assert topic.entry_set.count() == 2
    assert all(entry.body_markdown for entry in topic.entry_set.all())
    assert all(entry.body_html for entry in topic.entry_set.all())

    same_topic, created_again = onboarding.create_sample(user)
    assert same_topic.pk == topic.pk
    assert created_again is False
    assert Topic.objects.filter(owner=user, is_sample=True).count() == 1
    assert Entry.objects.filter(topic=topic).count() == 2


@pytest.mark.django_db
def test_onboarding_endpoints_are_gated_post_only_and_dismissal_is_user_scoped(client):
    user = User.objects.create_user(username='dismiss-one', password='pass-12345')
    RoleAssignment.objects.create(role=Role.objects.get(name='owner'), user=user)
    other = User.objects.create_user(username='dismiss-two', password='pass-12345')
    sample_url = reverse('learning_logs:create_sample')
    dismiss_url = reverse('learning_logs:onboarding_dismiss')

    client.force_login(user)
    assert client.post(sample_url).status_code == 404
    enable_flags('onboarding')
    assert client.get(sample_url).status_code == 405
    assert client.post(sample_url).status_code == 302
    assert Topic.objects.filter(owner=user, is_sample=True).count() == 1
    assert client.post(dismiss_url).status_code == 302
    setting = Setting.objects.get(
        key='onboarding.dismissed', scope_type=ScopeType.USER, scope_id=user.pk
    )
    assert setting.value is True
    assert onboarding.is_dismissed(user)
    assert not onboarding.is_dismissed(other)
    assert b'Make this space yours' not in client.get(reverse('learning_logs:topics')).content


@pytest.mark.django_db
def test_sample_action_requires_topic_and_entry_permissions(client):
    viewer = User.objects.create_user(username='onboarding-viewer', password='pass-12345')
    RoleAssignment.objects.create(role=Role.objects.get(name='viewer'), user=viewer)
    enable_flags('onboarding')
    client.force_login(viewer)

    assert client.post(reverse('learning_logs:create_sample')).status_code == 403
    assert not Topic.objects.filter(owner=viewer, is_sample=True).exists()


@pytest.mark.django_db
def test_onboarding_card_progress_and_empty_state_sample_cta(client):
    user = User.objects.create_user(username='onboarding-screen', password='pass-12345')
    RoleAssignment.objects.create(role=Role.objects.get(name='owner'), user=user)
    enable_flags('onboarding')
    client.force_login(user)
    response = client.get(reverse('learning_logs:topics'))
    assert response.status_code == 200
    assert b'Make this space yours' in response.content
    assert b'Create a sample topic' in response.content
    assert b'Create a topic' in response.content
    assert b'Write an entry' in response.content
    assert b'Not enabled yet' in response.content


@pytest.mark.django_db
def test_public_features_follow_global_feature_flags(client):
    response = client.get(reverse('learning_logs:index'))
    assert b'Find the thread again' not in response.content

    enable_flags('search')
    response = client.get(reverse('learning_logs:index'))
    assert b'Find the thread again' in response.content
