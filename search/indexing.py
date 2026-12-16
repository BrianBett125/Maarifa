"""Owner-scoped, idempotent indexing of live learning content."""
from itertools import islice

from django.contrib.contenttypes.models import ContentType
from django.contrib.postgres.search import SearchVector
from django.db import transaction
from django.utils.html import strip_tags

from learning_logs.models import Entry, Topic
from .models import SearchDocument


def index_object(model_label, object_id):
    model = {'learning_logs.topic': Topic, 'learning_logs.entry': Entry}.get(model_label.lower())
    if model is None:
        return False
    try:
        obj = model.all_objects.select_related('topic').get(pk=object_id) if model is Entry else model.all_objects.get(pk=object_id)
    except model.DoesNotExist:
        SearchDocument.objects.filter(content_type=ContentType.objects.get_for_model(model), object_id=object_id).delete()
        return False
    if model is Entry:
        title = obj.title.strip() or obj.topic.text
        body = strip_tags(obj.body_html)
        owner_id = obj.topic.owner_id
        updated = obj.updated_at
    else:
        title, body, owner_id, updated = obj.text, '', obj.owner_id, obj.date_added
    ct = ContentType.objects.get_for_model(model)
    SearchDocument.objects.filter(content_type=ct, object_id=obj.pk).exclude(owner_id=owner_id).delete()
    doc, _ = SearchDocument.objects.update_or_create(
        owner_id=owner_id, content_type=ct, object_id=obj.pk,
        defaults={'title': title[:200], 'body_text': body, 'updated_at': updated},
    )
    SearchDocument.objects.filter(pk=doc.pk).update(tsv=SearchVector('title', 'body_text', config='simple'))
    return True


class SearchIndexer:
    """Coordinate task scheduling and the synchronous indexing adapter."""

    @staticmethod
    def index(model_label, object_id):
        return index_object(model_label, object_id)

    @staticmethod
    def enqueue(instance):
        """Run after commit so workers cannot observe an uncommitted content row."""
        label, object_id = instance._meta.label_lower, instance.pk

        def enqueue():
            from .tasks import index_search_document, index_topic_entries
            index_search_document.delay(label, object_id)
            if isinstance(instance, Topic):
                index_topic_entries.delay(object_id)
        transaction.on_commit(enqueue)


def reindex_all(chunk_size=500):
    count = 0
    for model in (Topic, Entry):
        ct = ContentType.objects.get_for_model(model)
        source = model.all_objects.order_by('pk')
        if model is Entry:
            source = source.select_related('topic')
        objects = source.iterator(chunk_size=chunk_size)
        while batch := list(islice(objects, chunk_size)):
            documents = []
            owner_by_id = {}
            for obj in batch:
                if model is Entry:
                    title = obj.title.strip() or obj.topic.text
                    body = strip_tags(obj.body_html)
                    owner_id, updated = obj.topic.owner_id, obj.updated_at
                else:
                    title, body, owner_id, updated = obj.text, '', obj.owner_id, obj.date_added
                documents.append(SearchDocument(
                    owner_id=owner_id, content_type=ct, object_id=obj.pk,
                    title=title[:200], body_text=body, updated_at=updated,
                ))
                owner_by_id[obj.pk] = owner_id
            for owner_id in set(owner_by_id.values()):
                owned_ids = [object_id for object_id, item_owner in owner_by_id.items() if item_owner == owner_id]
                SearchDocument.objects.filter(content_type=ct, object_id__in=owned_ids).exclude(
                    owner_id=owner_id
                ).delete()
            SearchDocument.objects.bulk_create(
                documents, batch_size=chunk_size, update_conflicts=True,
                unique_fields=['owner', 'content_type', 'object_id'],
                update_fields=['title', 'body_text', 'updated_at'],
            )
            ids = [obj.pk for obj in batch]
            SearchDocument.objects.filter(content_type=ct, object_id__in=ids).update(
                tsv=SearchVector('title', 'body_text', config='simple')
            )
            count += len(batch)
        # One anti-join delete reconciles purged sources without loading every
        # indexed id into process memory or issuing one query per document.
        SearchDocument.objects.filter(content_type=ct).exclude(
            object_id__in=model.all_objects.values('pk')
        ).delete()
    return count
