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


def connect():
    from learning_logs.models import Entry, Topic

    post_save.connect(queue_embedding, sender=Topic, dispatch_uid='llm.embed_topic_after_save')
    post_save.connect(queue_embedding, sender=Entry, dispatch_uid='llm.embed_entry_after_save')


connect()
