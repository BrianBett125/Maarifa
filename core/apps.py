from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'
    verbose_name = 'Core configuration'

    def ready(self):
        # Importing the module connects the login/logout audit receivers
        # (Phase 12). Imported here, not at module load, so the signal
        # registration happens once the app registry is ready.
        from . import signals  # noqa: F401
