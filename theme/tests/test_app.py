"""Phase F1 gate tests: the ``theme`` app is installed and loadable.

Phase F1 scaffolds the app that owns the design system -- its shared static
assets and the one base layout every page extends. These gates prove the
scaffold is wired correctly: the app is installed, its config class loads, its
base template resolves from the app itself, and its ``static/`` directory is
discoverable by Django's app-directories finder. They do not exercise the
tokens, components, and scripts that later phases add.
"""

from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.staticfiles.finders import AppDirectoriesFinder, get_finders
from django.template.loader import get_template


def test_theme_app_is_installed():
    """The app is registered and Django can resolve its AppConfig."""
    assert 'theme' in settings.INSTALLED_APPS
    config = apps.get_app_config('theme')
    assert config.name == 'theme'
    assert config.label == 'theme'


def test_theme_app_loads_its_own_appconfig_class():
    """The AppConfig subclass is loaded, not the generic default."""
    from theme.apps import ThemeConfig

    assert isinstance(apps.get_app_config('theme'), ThemeConfig)


def test_base_template_resolves_from_the_theme_app():
    """``theme/base.html`` is found, and the app's own copy is the one found.

    Pages extend this template, so a resolution that quietly fell through to a
    same-named file in another app would be a silent wiring bug. Pin the origin.
    """
    template = get_template('theme/base.html')

    assert template.origin is not None
    assert Path(template.origin.name) == (
        Path(settings.BASE_DIR) / 'theme' / 'templates' / 'theme' / 'base.html'
    )


def test_static_files_are_discoverable():
    """The app's ``static/`` directory is registered with the file finder.

    The app-directories finder only registers an app once its ``static/``
    directory exists, so this gate proves the design system's assets already
    have a served home (``theme/static/theme/``) before Phase F2 fills it.
    """
    finder = next(
        f for f in get_finders() if isinstance(f, AppDirectoriesFinder)
    )

    assert 'theme' in finder.storages
    assert Path(finder.storages['theme'].location) == (
        Path(settings.BASE_DIR) / 'theme' / 'static'
    )
