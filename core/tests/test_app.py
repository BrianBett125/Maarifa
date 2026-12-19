"""Phase 6 gate tests: the ``core`` app is installed and loadable.

Phase 6 scaffolds the app that will own the database-driven configuration
engine. These gates prove the scaffold is wired correctly -- the app is
installed, its config and URLconf import, and its initial migration is part of
the migration graph -- without exercising behaviour that does not exist yet.
"""

from django.apps import apps
from django.conf import settings
from django.db.migrations.loader import MigrationLoader
from django.urls import URLResolver, get_resolver


def test_core_app_is_installed():
    """The app is registered and Django can resolve its AppConfig."""
    assert 'core' in settings.INSTALLED_APPS
    config = apps.get_app_config('core')
    assert config.name == 'core'
    assert config.label == 'core'


def test_core_app_loads_its_own_appconfig_class():
    """The AppConfig subclass is loaded, not the generic default."""
    from core.apps import CoreConfig

    assert isinstance(apps.get_app_config('core'), CoreConfig)


def test_core_urls_are_mounted_under_their_prefix():
    """Learner-facing preference routes are owned by the core URLconf."""
    from core import urls

    assert urls.app_name == 'core'
    assert {pattern.name for pattern in urls.urlpatterns} == {
        'settings', 'set_theme', 'set_language',
    }

    namespaces = {
        pattern.namespace
        for pattern in get_resolver().url_patterns
        if isinstance(pattern, URLResolver)
    }
    assert 'core' in namespaces


def test_initial_migration_is_part_of_the_graph():
    """The initial migration exists on disk, anchoring later migrations."""
    loader = MigrationLoader(None, ignore_no_migrations=True)

    assert ('core', '0001_initial') in loader.disk_migrations
