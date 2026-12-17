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
