from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from learning_logs.models import Entry, Topic
from .indexing import SearchIndexer
from .models import SearchDocument


@receiver(post_save, sender=Topic)
@receiver(post_save, sender=Entry)
def schedule_index(sender, instance, **kwargs):
    SearchIndexer.enqueue(instance)


@receiver(post_delete, sender=Topic)
@receiver(post_delete, sender=Entry)
def remove_index(sender, instance, **kwargs):
    from django.contrib.contenttypes.models import ContentType
    ct = ContentType.objects.get_for_model(sender)
    SearchDocument.objects.filter(content_type=ct, object_id=instance.pk).delete()
