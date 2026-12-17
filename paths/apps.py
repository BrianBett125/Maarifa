from django.apps import AppConfig


class PathsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'paths'

    def ready(self):
        from django.db.models.signals import pre_delete
        from learning_logs.models import Entry
        from .signals import preserve_unavailable_entry_link

        pre_delete.connect(
            preserve_unavailable_entry_link,
            sender=Entry,
            dispatch_uid='paths.preserve_unavailable_entry_link',
        )
