from celery import shared_task

from .indexing import index_object
from learning_logs.models import Entry


@shared_task(ignore_result=True, autoretry_for=(Exception,), retry_backoff=True, max_retries=5)
def index_search_document(model_label, object_id):
    return index_object(model_label, object_id)


@shared_task(ignore_result=True, autoretry_for=(Exception,), retry_backoff=True, max_retries=5)
def index_topic_entries(topic_id):
    """Refresh entry titles and ownership when their parent topic changes."""
    count = 0
    for entry_id in Entry.all_objects.filter(topic_id=topic_id).order_by('pk').values_list('pk', flat=True).iterator(chunk_size=500):
        count += bool(index_object('learning_logs.entry', entry_id))
    return count
