"""Seed the entry-template flag and per-user cap."""

from django.db import migrations


def seed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    Setting.objects.update_or_create(
        key='templates.max_per_user', scope_type='global', scope_id=None,
        defaults={
            'value': 50,
            'value_type': 'int',
            'description': 'Maximum number of reusable entry templates per learner.',
        },
    )
    FeatureFlag.objects.update_or_create(
        key='entry_templates',
        defaults={
            'enabled': False,
            'rollout': {},
            'description': 'Choose, create, and manage reusable entry templates.',
        },
    )


def unseed(apps, schema_editor):
    apps.get_model('core', 'Setting').objects.filter(
        key='templates.max_per_user', scope_type='global', scope_id__isnull=True,
    ).delete()
    apps.get_model('core', 'FeatureFlag').objects.filter(key='entry_templates').delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0025_seed_collection_permission')]
    operations = [migrations.RunPython(seed, unseed)]
