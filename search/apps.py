from django.apps import AppConfig


class SearchConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'search'

    def ready(self):
        from django.contrib.postgres.lookups import TrigramWordSimilar
        from django.db.models import CharField, TextField

        CharField.register_lookup(TrigramWordSimilar)
        TextField.register_lookup(TrigramWordSimilar)
        from . import signals  # noqa: F401
