"""Pytest bootstrap for the Maarifa project.

Deliberately sets no environment variables. ``ll_project.settings`` reads its
configuration at import time, and pytest-django imports that module from its
``pytest_load_initial_conftests`` hook, which runs *before* the root conftest is
loaded. An ``os.environ.setdefault`` here would therefore land after settings
were already built and would silently do nothing -- which is exactly the bug that
left CI red while local runs (which have a ``.env``) passed.

The test environment is supplied from outside this file:

* locally, a ``.env`` file, loaded by ``load_dotenv`` inside settings;
* in CI, the ``env:`` block of ``.github/workflows/ci.yml``.

Both must define ``DJANGO_SECRET_KEY`` and ``SETTINGS_ENCRYPTION_KEY`` (the two
settings with no usable in-code default) alongside ``DATABASE_URL`` and
``REDIS_URL``.
"""

import importlib

import pytest

_MIGRATION_APPS = None


@pytest.fixture(autouse=True)
def restore_seeded_rbac_catalog(request):
    """Restore migration-seeded catalog rows after browser tests flush the DB."""
    fixture_names = set(request.fixturenames)
    if not ({'db', 'transactional_db', 'live_server'} & fixture_names) and not request.node.get_closest_marker('django_db'):
        return

    request.getfixturevalue(
        'transactional_db' if 'live_server' in fixture_names else 'db'
    )
    from core.models import (
        FeatureFlag, Permission, Role, ScheduleConfig, Setting, WorkflowDefinition,
    )
    from learning_logs.models import EntryTemplate

    template_migration = importlib.import_module('learning_logs.migrations.0017_entrytemplate')
    sample_template_migration = importlib.import_module(
        'learning_logs.migrations.0018_g1_8_sample_topic'
    )
    required_permissions = {
        'topic.view', 'entry.view', 'collection.view', 'bookmark.manage', 'tag.manage',
        'quiz.view', 'quiz.manage', 'self_assessment.manage', 'api.token.create', 'deck.manage',
    }
    catalog_exists = (
        Role.objects.filter(name='owner').exists()
        and Permission.objects.filter(codename__in=required_permissions).count()
        == len(required_permissions)
        and EntryTemplate.objects.filter(is_system=True, owner__isnull=True).count()
        >= len(template_migration.SYSTEM_TEMPLATES)
        and EntryTemplate.objects.filter(
            is_system=True, owner__isnull=True, name='First learning note'
        ).exists()
        and FeatureFlag.objects.filter(key__in={'exports', 'imports'}).count() == 2
        and Setting.objects.filter(key__in={
            'exports.formats', 'exports.max_mb', 'exports.link_ttl_minutes',
            'imports.max_mb', 'imports.max_entries',
        }, scope_type='global', scope_id=None).count() == 5
        and ScheduleConfig.objects.filter(name='portability.cleanup').exists()
        and FeatureFlag.objects.filter(key__in={'tasks', 'pomodoro', 'calendar'}).count() == 3
        and Setting.objects.filter(key__in={
            'pomodoro.default_minutes', 'pomodoro.break_minutes',
            'pomodoro.long_break_minutes', 'pomodoro.max_minutes',
        }, scope_type='global', scope_id=None).count() == 4
        and WorkflowDefinition.objects.filter(key='task', entity='task').exists()
        and ScheduleConfig.objects.filter(name='productivity.pomodoro_sweep').exists()
    )
    if catalog_exists:
        return

    global _MIGRATION_APPS
    if _MIGRATION_APPS is None:
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        _MIGRATION_APPS = MigrationExecutor(connection).loader.project_state().apps

    apps = _MIGRATION_APPS
    importlib.import_module('core.migrations.0009_seed_rbac').seed_rbac(apps, None)
    importlib.import_module('core.migrations.0025_seed_collection_permission').seed(apps, None)
    importlib.import_module('core.migrations.0026_seed_entry_templates').seed(apps, None)
    importlib.import_module('core.migrations.0027_g17_domain_permissions').seed_permissions(apps)
    importlib.import_module('core.migrations.0033_g36_quiz_defaults').seed(apps, None)
    importlib.import_module('core.migrations.0042_g51_api_defaults').seed(apps, None)
    importlib.import_module('core.migrations.0043_g52_portability_defaults').seed(apps, None)
    importlib.import_module('productivity.migrations.0002_g57_seed').seed(apps, None)

    EntryTemplate = apps.get_model('learning_logs', 'EntryTemplate')
    existing = set(EntryTemplate.objects.filter(
        is_system=True, owner__isnull=True,
    ).values_list('name', flat=True))
    EntryTemplate.objects.bulk_create([
        EntryTemplate(
            owner=None, name=name, description=description,
            body_markdown=body, is_system=True,
        )
        for name, description, body in template_migration.SYSTEM_TEMPLATES
        if name not in existing
    ])
    sample_template_migration.seed_sample_template(apps, None)
