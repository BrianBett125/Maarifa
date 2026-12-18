"""Background model work; never called inline from a content save path."""

from celery import shared_task


@shared_task(name='services.llm.tasks.embed_learning_content', ignore_result=True)
def embed_learning_content(content_type_id, object_id):
    from django.contrib.contenttypes.models import ContentType
    from django.core.exceptions import ObjectDoesNotExist

    from .errors import LLMError
    from .storage import embed_content

    try:
        content_type = ContentType.objects.get_for_id(content_type_id)
        model = content_type.model_class()
        obj = model.objects.get(pk=object_id)
        embed_content(obj)
    except (ContentType.DoesNotExist, ObjectDoesNotExist):
        return
    except LLMError:
        # Embedding is fail-soft; model availability never blocks content saving.
        return
