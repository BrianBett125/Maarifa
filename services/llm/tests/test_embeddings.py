import math

import pytest
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.utils import timezone

from learning_logs.models import Entry, Topic
from services.llm.errors import InvalidInput
from services.llm.models import Embedding
from services.llm.storage import embed_content, nearest_neighbors, validate_vector


def _vector(value):
    return [value] + [0.0] * 383


@pytest.mark.django_db
def test_embedding_skips_unchanged_content_rebuilds_changes_and_isolates_owners(user, other_user, llm_cache):
    topic = Topic.objects.create(owner=user, text='Plant cells')
    foreign = Topic.objects.create(owner=other_user, text='Plant cells')
    local_vector = _vector(1.0)
    other_vector = _vector(0.0)
    calls = []

    def encode(texts):
        calls.extend(texts)
        return {'vectors': [local_vector if 'Plant' in texts[0] else other_vector], 'dim': 384}

    local = embed_content(topic, model_name='fixture-v1', encode=encode)
    unchanged = embed_content(topic, model_name='fixture-v1', encode=encode)
    remote = embed_content(foreign, model_name='fixture-v1', encode=encode)
    assert local.pk == unchanged.pk and len(calls) == 2
    assert local.content_hash == unchanged.content_hash
    assert nearest_neighbors(user, local_vector) == [local]
    assert nearest_neighbors(other_user, other_vector) == [remote]

    topic.text = 'A changed plant topic'
    topic.save(update_fields=['text'])
    rebuilt = embed_content(topic, model_name='fixture-v1', encode=encode)
    assert rebuilt.pk == local.pk and rebuilt.content_hash != local.content_hash
    assert len(calls) == 3


@pytest.mark.django_db
def test_embedding_validation_rejects_wrong_owner_type_and_vector(user, other_user, llm_cache):
    topic = Topic.objects.create(owner=user, text='Plant cells')
    content_type = ContentType.objects.get_for_model(Topic)
    wrong_owner = Embedding(
        user=other_user, content_type=content_type, object_id=topic.pk,
        vector=_vector(1.0), model='fixture', content_hash='a' * 64,
    )
    with pytest.raises(ValidationError, match='content owner'):
        wrong_owner.full_clean()

    user_type = ContentType.objects.get_for_model(type(user))
    unsupported = Embedding(
        user=user, content_type=user_type, object_id=user.pk,
        vector=_vector(1.0), model='fixture', content_hash='a' * 64,
    )
    with pytest.raises(ValidationError, match='only reference a topic or entry'):
        unsupported.full_clean()

    for bad in ([], [0.0], [float('nan')] + [0.0] * 383, ['bad'] + [0.0] * 383):
        with pytest.raises(InvalidInput):
            validate_vector(bad)
    assert math.isfinite(validate_vector(_vector(1.0))[0])


@pytest.mark.django_db
def test_entry_embedding_belongs_to_topic_owner_and_deleted_content_is_excluded(user, llm_cache):
    topic = Topic.objects.create(owner=user, text='Biology')
    entry = Entry.objects.create(topic=topic, title='Cell walls', body_markdown='Cellulose.')
    vector = _vector(0.5)
    row = embed_content(entry, model_name='fixture-v1', encode=lambda texts: {'vectors': [vector], 'dim': 384})
    assert row.user_id == user.pk
    assert nearest_neighbors(user, vector) == [row]

    topic.deleted_at = timezone.now()
    topic.save(update_fields=['deleted_at'])
    assert nearest_neighbors(user, vector) == []


@pytest.mark.django_db(transaction=True)
def test_content_saves_queue_background_embedding_without_blocking(user, ai_enabled, monkeypatch, llm_cache):
    queued = []
    monkeypatch.setattr(
        'services.llm.tasks.embed_learning_content.delay',
        lambda content_type_id, object_id: queued.append((content_type_id, object_id)),
    )
    topic = Topic.objects.create(owner=user, text='Physics')
    entry = Entry.objects.create(topic=topic, title='Motion', body_markdown='Velocity changes.')
    assert len(queued) == 2
    assert queued[0][1] == topic.pk and queued[1][1] == entry.pk
