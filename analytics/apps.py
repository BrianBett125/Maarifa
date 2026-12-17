from django.apps import AppConfig


class AnalyticsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'analytics'

    def ready(self):
        from django.contrib.auth import get_user_model
        from django.db.models.signals import post_save
        from .signals import seed_default_goal
        from core.models import Setting
        from django.db.models.signals import post_delete
        from .signals import rebuild_user_timezone_aggregates
        from celery.signals import task_prerun, task_postrun, task_failure
        from .signals import _task_started, _task_finished, _task_failed

        post_save.connect(seed_default_goal, sender=get_user_model(), dispatch_uid='analytics.seed_default_goal')
        post_save.connect(rebuild_user_timezone_aggregates, sender=Setting, dispatch_uid='analytics.rebuild_timezone_save')
        post_delete.connect(rebuild_user_timezone_aggregates, sender=Setting, dispatch_uid='analytics.rebuild_timezone_delete')
        task_prerun.connect(_task_started, dispatch_uid='analytics.task_started')
        task_postrun.connect(_task_finished, dispatch_uid='analytics.task_finished')
        task_failure.connect(_task_failed, dispatch_uid='analytics.task_failed')
