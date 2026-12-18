import uuid
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from core.models import FeatureFlag
from learning_logs.models import Entry, Topic
from services.llm.models import AIConsent, Summary
from services.llm.summary_service import entry_content_hash, request_summary


@pytest.fixture
def learner(db):
    return User.objects.create_user(username='summary-learner', password='a-long-test-password')


@pytest.fixture
def note(learner):
    topic = Topic.objects.create(owner=learner, text='Physics')
    return Entry.objects.create(topic=topic, title='Gravity', body_markdown='Gravity attracts mass.')


def _flag(key, enabled=True):
    FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': enabled, 'rollout': {}})


@pytest.mark.django_db(transaction=True)
def test_summary_requests_coalesce_by_hash_and_changed_content_queues_new_work(learner, note):
    _flag('ai')
    _flag('ai_summaries')
    with patch('services.llm.tasks.generate_entry_summary.delay') as enqueue:
        first = request_summary(note)
        duplicate = request_summary(note)
        assert first.pk == duplicate.pk
        assert enqueue.call_count == 1
        note.body_markdown = 'Gravity attracts all objects with mass.'
        note.save()
        changed = request_summary(note)
    assert changed.request_id != first.request_id
    assert changed.content_hash == entry_content_hash(note)
    assert enqueue.call_count == 2


@pytest.mark.django_db(transaction=True)
def test_failed_summary_requests_are_idempotent_until_explicit_retry(learner, note):
    summary = Summary.objects.create(
        entry=note, content_hash=entry_content_hash(note), status='failed',
        error_code='model_unavailable', text='',
    )
    with patch('services.llm.tasks.generate_entry_summary.delay') as enqueue:
        assert request_summary(note).pk == summary.pk
        assert enqueue.call_count == 0
        retried = request_summary(note, retry_failed=True)
    assert retried.pk == summary.pk and retried.status == 'pending'
    assert retried.request_id
    assert enqueue.call_count == 1


@pytest.mark.django_db
def test_old_task_cannot_overwrite_newer_request_or_changed_entry(learner, note, monkeypatch):
    from services.llm import tasks

    first_id, second_id = uuid.uuid4(), uuid.uuid4()
    row = Summary.objects.create(
        entry=note, content_hash=entry_content_hash(note), request_id=second_id,
        status='pending', text='',
    )
    monkeypatch.setattr('services.llm.gateway.call', lambda *args, **kwargs: pytest.fail('stale request reached model'))
    tasks.generate_entry_summary.run(note.pk, learner.pk, row.content_hash, str(first_id))
    assert Summary.objects.get(pk=row.pk).request_id == second_id
    note.body_markdown = 'Changed after request.'
    note.save()
    tasks.generate_entry_summary.run(note.pk, learner.pk, row.content_hash, str(second_id))
    stale = Summary.objects.get(pk=row.pk)
    assert stale.status == 'failed' and stale.error_code == 'stale_content' and stale.stale


@pytest.mark.django_db
def test_task_drops_result_if_content_changes_during_gateway_call(learner, note, monkeypatch):
    from services.llm import tasks

    _flag('ai')
    _flag('ai_summaries')
    request_id = uuid.uuid4()
    row = Summary.objects.create(
        entry=note, content_hash=entry_content_hash(note), request_id=request_id,
        status='pending', text='',
    )

    def change_then_return(*_args, **_kwargs):
        note.body_markdown = 'Source changed during generation.'
        note.save()
        return {'ok': True, 'result': {'summary': 'Old generated answer.', 'key_points': []}, 'model': 'fixture', 'prompt_version': '1'}

    monkeypatch.setattr('services.llm.gateway.call', change_then_return)
    tasks.generate_entry_summary.run(note.pk, learner.pk, row.content_hash, str(request_id))
    stale = Summary.objects.get(pk=row.pk)
    assert stale.status == 'failed' and stale.stale
    assert stale.text == ''


@pytest.mark.django_db
def test_explain_is_owner_scoped_feature_gated_and_uses_limited_context(learner, note, monkeypatch):
    other = User.objects.create_user(username='other-learner', password='a-long-test-password')
    from django.utils import timezone
    AIConsent.objects.create(user=learner, accepted_at=timezone.now())
    _flag('ai')
    _flag('ai_assistant')
    seen = {}

    def call(_user, _capability, payload):
        seen.update(payload)
        return {'ok': True, 'result': {'explanation': 'A grounded explanation.', 'examples': []}}

    monkeypatch.setattr('services.llm.content_views.gateway.call', call)
    client = Client()
    client.force_login(learner)
    response = client.post(reverse('llm:explain_entry', args=[note.pk]), {'concept': 'gravity', 'level': 'beginner'})
    assert response.status_code == 200
    assert seen['context'].startswith('Gravity')
    assert len(seen['context']) <= 12_000
    assert 'HX-Request' in response.headers['Vary']
    client.force_login(other)
    assert client.post(reverse('llm:explain_entry', args=[note.pk]), {'concept': 'gravity', 'level': 'beginner'}).status_code == 404


@pytest.mark.django_db
def test_summary_and_explain_routes_are_hidden_when_capability_flags_are_off(learner, note):
    _flag('ai')
    _flag('ai_summaries', enabled=False)
    _flag('ai_assistant', enabled=False)
    client = Client()
    client.force_login(learner)
    assert client.post(reverse('llm:summarize_entry', args=[note.pk])).status_code == 404
    assert client.post(reverse('llm:explain_entry', args=[note.pk]), {'concept': 'mass', 'level': 'beginner'}).status_code == 404
