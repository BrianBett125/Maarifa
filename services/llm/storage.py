"""Owner-checked vector persistence and nearest-neighbour retrieval."""

import hashlib

from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from pgvector.django import CosineDistance

from learning_logs.models import Entry, Topic

from .embeddings import DEFAULT_EMBEDDING_MODEL, embed_texts
from .errors import InvalidInput
from .models import Embedding


def content_text(obj):
    if isinstance(obj, Topic):
        return obj.text
    if isinstance(obj, Entry):
        return f'{obj.title}\n{obj.body_markdown}'
    raise InvalidInput('Only topics and entries can be embedded.')


def _live_owned_object(obj):
    if isinstance(obj, Topic):
        return obj.deleted_at is None
    return obj.deleted_at is None and obj.topic.deleted_at is None


def embed_content(obj, *, model_name=None, encode=embed_texts):
    """Embed a live owned topic or entry, skipping unchanged content hashes."""
    if not isinstance(obj, (Topic, Entry)) or not _live_owned_object(obj):
        raise InvalidInput('Only live topics and entries can be embedded.')
    owner_id = obj.owner_id if isinstance(obj, Topic) else obj.topic.owner_id
    text = content_text(obj).strip()
    if not text:
        return None
    model_name = model_name or DEFAULT_EMBEDDING_MODEL
    digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
    content_type = ContentType.objects.get_for_model(obj)
    row = Embedding.objects.filter(
        content_type=content_type, object_id=obj.pk, model=model_name,
    ).first()
    if row and row.content_hash == digest:
        return row
    vectors = encode([text])['vectors']
    vector = vectors[0]
    if row is None:
        row = Embedding(
            user_id=owner_id, content_type=content_type, object_id=obj.pk,
            model=model_name, content_hash=digest, vector=vector,
        )
    else:
        row.user_id = owner_id
        row.content_hash = digest
        row.vector = vector
    row.full_clean()
    row.save()
    return row


def nearest_neighbors(user, vector, *, limit=10, content_type=None):
    """Return cosine-nearest live content owned by ``user`` only."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise InvalidInput('The result limit must be between 1 and 100.')
    vector = validate_vector(vector)
    topic_type = ContentType.objects.get_for_model(Topic)
    entry_type = ContentType.objects.get_for_model(Entry)
    visible_topics = Topic.objects.filter(
        owner=user, deleted_at__isnull=True,
    ).values('pk')
    visible_entries = Entry.objects.filter(
        topic__owner=user, deleted_at__isnull=True, topic__deleted_at__isnull=True,
    ).values('pk')
    rows = Embedding.objects.filter(user=user).filter(
        Q(content_type=topic_type, object_id__in=visible_topics)
        | Q(content_type=entry_type, object_id__in=visible_entries)
    )
    if content_type:
        rows = rows.filter(content_type=content_type)
    return list(rows.annotate(distance=CosineDistance('vector', vector)).order_by('distance', 'pk')[:limit])


def validate_vector(vector):
    """Validate a caller-provided query embedding before reaching PostgreSQL."""
    if not isinstance(vector, (list, tuple)) or len(vector) != 384:
        raise InvalidInput('The query vector has the wrong number of dimensions.')
    try:
        values = [float(value) for value in vector]
    except (TypeError, ValueError, OverflowError) as exc:
        raise InvalidInput('The query vector must contain numbers.') from exc
    import math
    if any(not math.isfinite(value) for value in values):
        raise InvalidInput('The query vector must contain finite numbers.')
    return values
