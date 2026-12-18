"""Background model work; never called inline from a content save path."""

from celery import shared_task
from django.core.cache import cache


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


@shared_task(name='services.llm.tasks.generate_entry_summary', ignore_result=True)
def generate_entry_summary(entry_id, owner_id, content_hash, request_id):
    from django.contrib.auth import get_user_model
    from django.conf import settings as django_settings
    from django.db import transaction

    from learning_logs.models import Entry
    from . import gateway
    from .models import Summary
    from .summary_service import context_max_chars, entry_content_hash, summary_max_words
    from core.config import feature_enabled

    try:
        entry = Entry.objects.select_related('topic').get(
            pk=entry_id, topic__owner_id=owner_id,
            deleted_at__isnull=True, topic__deleted_at__isnull=True,
        )
    except Entry.DoesNotExist:
        Summary.objects.filter(entry_id=entry_id, request_id=request_id).delete()
        return
    if entry_content_hash(entry) != content_hash:
        Summary.objects.filter(entry_id=entry_id, request_id=request_id).update(
            status='failed', error_code='stale_content',
        )
        return
    owner = get_user_model().objects.filter(pk=entry.topic.owner_id).first()
    if owner is None:
        Summary.objects.filter(entry_id=entry_id, request_id=request_id).delete()
        return
    if not feature_enabled('ai', user=owner) or not feature_enabled('ai_summaries', user=owner):
        Summary.objects.filter(entry_id=entry_id, request_id=request_id).delete()
        return
    if not Summary.objects.filter(
        entry_id=entry_id, request_id=request_id, content_hash=content_hash, status='pending',
    ).exists():
        return
    generation_lock = f'llm:summary-generation:{request_id}'
    lock_ttl = max(120, django_settings.LLM_CLAUDE_TIMEOUT_SECONDS * 2)
    try:
        acquired = cache.add(generation_lock, True, timeout=lock_ttl)
    except Exception:
        Summary.objects.filter(entry_id=entry_id, request_id=request_id).update(
            status='failed', error_code='model_unavailable',
        )
        return
    if not acquired:
        return
    try:
        result = gateway.call(owner, 'summarize', {
            'text': f'{entry.display_title}\n{entry.body_markdown}'[:context_max_chars(owner)],
            'max_words': summary_max_words(owner),
        })
    except Exception:
        result = {'ok': False, 'error': {'code': 'model_unavailable'}}
    finally:
        try:
            cache.delete(generation_lock)
        except Exception:
            pass
    with transaction.atomic():
        current = Summary.objects.select_for_update().filter(entry_id=entry_id).first()
        if not current or str(current.request_id) != str(request_id):
            return
        try:
            latest = Entry.objects.select_related('topic').get(
                pk=entry_id, topic__owner_id=owner_id,
                deleted_at__isnull=True, topic__deleted_at__isnull=True,
            )
        except Entry.DoesNotExist:
            current.delete()
            return
        if entry_content_hash(latest) != content_hash:
            current.status = 'failed'
            current.error_code = 'stale_content'
            current.save()
            return
        if result.get('ok'):
            current.text = result['result']['summary']
            current.key_points = result['result']['key_points']
            current.prompt_version = result['prompt_version']
            current.model = result['model'][:120]
            current.status = 'ready'
            current.error_code = ''
            from django.utils import timezone
            current.created_at = timezone.now()
        else:
            current.status = 'failed'
            code = result.get('error', {}).get('code', 'model_unavailable')
            current.error_code = code if code in {'invalid_input', 'invalid_output', 'quota_exceeded', 'model_unavailable'} else 'model_unavailable'
        current.save()
