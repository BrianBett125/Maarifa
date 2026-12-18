from django.apps import AppConfig


class LLMConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'services.llm'
    label = 'llm_gateway'
    verbose_name = 'LLM gateway'

    def ready(self):
        from . import signals  # noqa: F401
