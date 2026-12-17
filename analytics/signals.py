"""User lifecycle hooks for first-run learning defaults."""

def seed_default_goal(sender, instance, created, **kwargs):
    if not created:
        return
    from core.config import settings
    from .models import Goal

    target = max(0, int(settings.get('goals.default_daily_minutes', default=30)))
    if target:
        Goal.objects.get_or_create(
            user=instance, metric='minutes', period='daily', target=target,
            defaults={'active': True},
        )


def rebuild_user_timezone_aggregates(sender, instance, **kwargs):
    """Rebuild local-date rows when a learner changes their time zone."""
    if instance.key != 'ui.timezone' or instance.scope_type != 'user' or instance.scope_id is None:
        return
    # post_save fires inside Setting.save, before its usual cache invalidation.
    # Clear here so the rebuild reads the just-written time zone.
    from django.core.cache import cache
    from core.values import setting_cache_key
    cache.delete(setting_cache_key(instance.key, instance.scope_type, instance.scope_id))
    from .aggregation import rebuild_aggregates

    rebuild_aggregates(user_ids=[instance.scope_id])


def _task_started(sender=None, task_id=None, task=None, **kwargs):
    from django.utils import timezone
    from .models import TaskExecution
    name = getattr(task, 'name', '') or getattr(sender, 'name', 'unknown')
    TaskExecution.objects.update_or_create(
        task_name=name,
        defaults={'task_id': task_id or '', 'status': 'running', 'started_at': timezone.now(), 'finished_at': None, 'error_type': ''},
    )


def _task_finished(sender=None, task_id=None, task=None, state=None, retval=None, **kwargs):
    from django.utils import timezone
    from .models import TaskExecution
    name = getattr(task, 'name', '') or getattr(sender, 'name', 'unknown')
    TaskExecution.objects.update_or_create(
        task_name=name,
        defaults={'task_id': task_id or '', 'status': state or 'success', 'finished_at': timezone.now(), 'error_type': ''},
    )


def _task_failed(sender=None, task_id=None, task=None, exception=None, **kwargs):
    from django.utils import timezone
    import logging
    from .models import TaskExecution
    name = getattr(task, 'name', '') or getattr(sender, 'name', 'unknown')
    logging.getLogger('analytics.tasks').error(
        'celery_task_failed',
        exc_info=(type(exception), exception, exception.__traceback__) if exception else None,
        extra={'task_name': name, 'task_id': task_id},
    )
    TaskExecution.objects.update_or_create(
        task_name=name,
        defaults={'task_id': task_id or '', 'status': 'failed', 'finished_at': timezone.now(), 'error_type': type(exception).__name__ if exception else 'UnknownError'},
    )
