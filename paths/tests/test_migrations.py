import pytest
from django.apps import apps
from importlib import import_module
from django.core.cache import cache

migration = import_module('paths.migrations.0002_seed_roadmaps')
seed = migration.seed
unseed = migration.unseed
schedules_migration = import_module('paths.migrations.0005_seed_study_schedules')


@pytest.mark.django_db
def test_roadmap_seed_migration_reverses_and_reapplies():
    Flag = apps.get_model('core', 'FeatureFlag')
    Setting = apps.get_model('core', 'Setting')
    Workflow = apps.get_model('core', 'WorkflowDefinition')
    unseed(apps, None)
    cache.clear()
    assert not Flag.objects.filter(key='roadmaps').exists()
    assert not Setting.objects.filter(key__in=[
        'paths.max_lessons_per_module', 'paths.default_lesson_minutes',
    ]).exists()
    assert Setting.objects.filter(key='paths.default_schedule').exists()
    assert not Workflow.objects.filter(key__in=['roadmap', 'lesson']).exists()

    seed(apps, None)
    cache.clear()
    assert Flag.objects.get(key='roadmaps').enabled
    assert Setting.objects.get(key='paths.default_lesson_minutes').value == 30
    assert set(Workflow.objects.filter(key__in=['roadmap', 'lesson']).values_list('key', flat=True)) == {'roadmap', 'lesson'}


@pytest.mark.django_db
def test_study_schedule_seed_migration_reverses_and_reapplies():
    Flag = apps.get_model('core', 'FeatureFlag')
    Setting = apps.get_model('core', 'Setting')
    schedules_migration.unseed(apps, None)
    cache.clear()
    assert not Flag.objects.filter(key='study_schedules').exists()
    assert not Setting.objects.filter(key='paths.default_schedule').exists()

    schedules_migration.seed(apps, None)
    cache.clear()
    assert Flag.objects.get(key='study_schedules').enabled
    assert Setting.objects.get(key='paths.default_schedule').value == {
        'days': [0, 1, 2, 3, 4], 'minutes_per_day': 45,
    }
