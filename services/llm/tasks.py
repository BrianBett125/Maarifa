"""Background model work; never called inline from a content save path."""

from celery import shared_task
from django.core.cache import cache


@shared_task(name='services.llm.tasks.run_ai_quality_evals', ignore_result=True)
def run_ai_quality_evals():
    """Nightly offline golden-contract release gate plus cost budget alert."""
    import logging
    from datetime import timedelta

    from django.core.management import call_command
    from django.db.models import Sum
    from django.utils import timezone

    from core.config import settings as app_settings
    from django.contrib.auth import get_user_model
    from .models import LLMAudit, LLMCostAlert

    logger = logging.getLogger('services.llm.evals')
    eval_args = ['--live'] if app_settings.get('ai.eval.live', default=False) else []
    eval_error = None
    try:
        call_command('run_ai_quality_evals', *eval_args)
    except Exception as exc:
        eval_error = exc
        logger.exception('Nightly AI quality evaluation failed.')
    since = timezone.now() - timedelta(days=30)
    active_user_ids = LLMAudit.objects.filter(created_at__gte=since).values_list('user_id', flat=True).distinct()
    for user in get_user_model().objects.filter(pk__in=active_user_ids).iterator():
        budget = app_settings.get('ai.cost_budget_usd', scope=user, default=0.0)
        fraction = app_settings.get('ai.cost_alert_fraction', scope=user, default=0.8)
        try:
            budget, fraction = float(budget), float(fraction)
        except (TypeError, ValueError, OverflowError):
            continue
        if budget <= 0 or not 0 < fraction <= 1:
            continue
        cost = LLMAudit.objects.filter(user=user, created_at__gte=since).aggregate(total=Sum('cost_estimate'))['total']
        if cost is not None and float(cost) >= budget * fraction:
            alert, created = LLMCostAlert.objects.get_or_create(
                user=user, alert_day=timezone.localdate(), defaults={
                    'estimated_cost': cost, 'budget': budget, 'fraction': fraction,
                },
            )
            if created:
                logger.warning(
                    'AI cost budget alert: alert_id=%s user_id=%s estimated_usd=%s budget_usd=%s threshold_fraction=%s',
                    alert.pk, user.pk, cost, budget, fraction,
                )
    if eval_error:
        raise eval_error


@shared_task(name='services.llm.tasks.embed_learning_content', ignore_result=True)
def embed_learning_content(content_type_id, object_id):
    from django.contrib.auth import get_user_model
    from django.contrib.contenttypes.models import ContentType
    from django.core.exceptions import ObjectDoesNotExist

    from .features import capability_enabled
    from learning_logs.models import Entry, Topic
    from .errors import LLMError
    from .storage import embed_content

    try:
        content_type = ContentType.objects.get_for_id(content_type_id)
        model = content_type.model_class()
        if model not in (Entry, Topic):
            return
        queryset = model.objects.select_related('topic') if model is Entry else model.objects
        obj = queryset.get(pk=object_id)
        owner_id = obj.topic.owner_id if model is Entry else obj.owner_id
        owner = get_user_model().objects.filter(pk=owner_id).first()
        if owner is None or not capability_enabled(owner, 'embed'):
            return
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
    from .features import capability_enabled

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
    if not capability_enabled(owner, 'summarize', feature_flag='ai_summaries'):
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


@shared_task(name='services.llm.tasks.suggest_entry_tags', ignore_result=True)
def suggest_entry_tags(entry_id, owner_id, content_hash):
    """Refresh learner-reviewed tag suggestions for the latest live entry."""
    import hashlib

    from django.contrib.auth import get_user_model
    from django.contrib.contenttypes.models import ContentType
    from django.db import transaction

    from .features import capability_enabled
    from learning_logs.models import ContentTag, Entry
    from learning_logs.tagging import _tag_for_name, normalize_name
    from . import gateway

    try:
        entry = Entry.objects.select_related('topic').get(
            pk=entry_id, topic__owner_id=owner_id,
            deleted_at__isnull=True, topic__deleted_at__isnull=True,
        )
    except Entry.DoesNotExist:
        return
    owner = get_user_model().objects.filter(pk=owner_id).first()
    if not owner or not capability_enabled(owner, 'categorize', feature_flag='ai_tagging'):
        return
    source = f'{entry.title.strip()}\n\n{entry.body_markdown}'.strip()[:12000]
    current_hash = hashlib.sha256(source.encode('utf-8')).hexdigest()
    if current_hash != content_hash:
        return
    result = gateway.call(owner, 'categorize', {'text': source})
    if not result.get('ok'):
        return
    content_type = ContentType.objects.get_for_model(Entry)
    with transaction.atomic():
        try:
            latest = Entry.objects.select_related('topic').get(
                pk=entry_id, topic__owner_id=owner_id,
                deleted_at__isnull=True, topic__deleted_at__isnull=True,
            )
        except Entry.DoesNotExist:
            return
        latest_source = f'{latest.title.strip()}\n\n{latest.body_markdown}'.strip()[:12000]
        if hashlib.sha256(latest_source.encode('utf-8')).hexdigest() != content_hash:
            return
        existing = ContentTag.objects.select_for_update().filter(
            content_type=content_type, object_id=entry_id, source=ContentTag.Source.AI,
        )
        existing.filter(status=ContentTag.Status.SUGGESTED).delete()
        accepted = set(ContentTag.objects.filter(
            content_type=content_type, object_id=entry_id,
            tag__owner=owner, status=ContentTag.Status.ACCEPTED,
        ).values_list('tag__slug', flat=True))
        dismissed = set(existing.filter(status=ContentTag.Status.DISMISSED).values_list('tag__slug', flat=True))
        seen = set()
        for raw in result['result'].get('tags', []):
            try:
                name = normalize_name(raw)
            except Exception:
                continue
            tag = _tag_for_name(owner, name)
            if tag.slug in seen or tag.slug in accepted or tag.slug in dismissed:
                continue
            seen.add(tag.slug)
            ContentTag.objects.get_or_create(
                tag=tag, content_type=content_type, object_id=entry_id,
                defaults={'source': ContentTag.Source.AI, 'status': ContentTag.Status.SUGGESTED},
            )
