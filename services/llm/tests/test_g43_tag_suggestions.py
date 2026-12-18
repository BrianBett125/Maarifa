import hashlib

import pytest
from django.contrib.contenttypes.models import ContentType

from core.models import FeatureFlag
from learning_logs import tagging
from learning_logs.models import ContentTag, Entry, Tag, Topic
from services.llm.tasks import suggest_entry_tags

pytestmark = pytest.mark.django_db


@pytest.fixture
def entry(user):
    topic = Topic.objects.create(owner=user, text='Biology')
    return Entry.objects.create(topic=topic, title='Cells', body_markdown='Cells contain DNA.')


def _hash(entry):
    source = f'{entry.title.strip()}\n\n{entry.body_markdown}'.strip()[:12000]
    return hashlib.sha256(source.encode()).hexdigest()


def _enable_tagging():
    FeatureFlag.objects.update_or_create(key='ai_tagging', defaults={'enabled': True, 'rollout': {}})


def test_suggestions_are_not_live_until_accepted(user, entry, ai_enabled, consented, monkeypatch):
    _enable_tagging()
    monkeypatch.setattr('services.llm.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'category': 'biology', 'tags': ['Cell Biology']},
    })

    suggest_entry_tags.run(entry.pk, user.pk, _hash(entry))

    assignment = ContentTag.objects.get(content_type=ContentType.objects.get_for_model(Entry), object_id=entry.pk)
    assert assignment.status == ContentTag.Status.SUGGESTED
    assert tagging.tags_for_object(user, entry) == []
    assignment.status = ContentTag.Status.ACCEPTED
    assignment.save(update_fields=['status'])
    assert [tag.name for tag in tagging.tags_for_object(user, entry)] == ['Cell Biology']


def test_dismissed_suggestions_do_not_reappear(user, entry, ai_enabled, consented, monkeypatch):
    _enable_tagging()
    monkeypatch.setattr('services.llm.gateway.call', lambda *args, **kwargs: {
        'ok': True, 'result': {'category': 'biology', 'tags': ['Cell Biology']},
    })
    suggest_entry_tags.run(entry.pk, user.pk, _hash(entry))
    assignment = ContentTag.objects.get(tag__owner=user, object_id=entry.pk)
    assignment.status = ContentTag.Status.DISMISSED
    assignment.save(update_fields=['status'])

    suggest_entry_tags.run(entry.pk, user.pk, _hash(entry))

    assert ContentTag.objects.filter(pk=assignment.pk, status=ContentTag.Status.DISMISSED).exists()
    assert Tag.objects.filter(owner=user).count() == 1


def test_stale_tag_task_does_not_call_model(user, entry, ai_enabled, consented, monkeypatch):
    _enable_tagging()
    called = []
    monkeypatch.setattr('services.llm.gateway.call', lambda *args, **kwargs: called.append(True))
    entry.body_markdown = 'Changed after task enqueue.'
    entry.save()

    suggest_entry_tags.run(entry.pk, user.pk, 'stale-hash')

    assert called == []
    assert not ContentTag.objects.filter(object_id=entry.pk, status=ContentTag.Status.SUGGESTED).exists()
