"""Queue local embedding refreshes after learning content is saved."""

from django.contrib.contenttypes.models import ContentType
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models.signals import post_save
import logging

logger = logging.getLogger(__name__)


def queue_embedding(sender, instance, **kwargs):
    content_type = ContentType.objects.get_for_model(sender)
    content_type_id = content_type.pk
    object_id = instance.pk
    owner_id = instance.owner_id if hasattr(instance, 'owner_id') else instance.topic.owner_id

    def enqueue():
        try:
            from core.config import feature_enabled
            from .tasks import embed_learning_content

            owner = get_user_model().objects.only('pk').get(pk=owner_id)
            if feature_enabled('ai', user=owner):
                embed_learning_content.delay(content_type_id, object_id)
        except Exception:
            # Broker or flag-store outages cannot roll back already-saved content.
            logger.warning('AI embedding enqueue failed; learning content was saved.')

    transaction.on_commit(enqueue)


def queue_tag_suggestions(sender, instance, **kwargs):
    """Debounce AI tagging after entry saves; the worker checks source freshness."""
    if sender.__name__ != 'Entry':
        return
    from hashlib import sha256

    source = f'{instance.title.strip()}\n\n{instance.body_markdown}'.strip()[:12000]
    content_hash = sha256(source.encode('utf-8')).hexdigest()
    entry_id = instance.pk
    owner_id = instance.topic.owner_id

    def enqueue():
        try:
            from core.config import feature_enabled
            from django.contrib.auth import get_user_model
            from .tasks import suggest_entry_tags

            owner = get_user_model().objects.only('pk').get(pk=owner_id)
            if feature_enabled('ai', user=owner) and feature_enabled('ai_tagging', user=owner):
                suggest_entry_tags.apply_async(
                    args=[entry_id, owner_id, content_hash], countdown=5,
                )
        except Exception:
            logger.warning('AI tag suggestion enqueue failed; learning content was saved.')

    transaction.on_commit(enqueue)


def connect():
    from learning_logs.models import Entry, Topic

    post_save.connect(queue_embedding, sender=Topic, dispatch_uid='llm.embed_topic_after_save')
    post_save.connect(queue_embedding, sender=Entry, dispatch_uid='llm.embed_entry_after_save')
    post_save.connect(queue_tag_suggestions, sender=Entry, dispatch_uid='llm.suggest_entry_tags_after_save')


connect()
