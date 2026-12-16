"""Seed the configurable search limits and disabled rollout flags."""
from django.db import migrations


SETTINGS = (
    ('search.min_query_length', 2, 'int', 'Minimum query length for search.'),
    ('search.palette_limit', 8, 'int', 'Maximum content results shown in the command palette.'),
    ('search.fuzzy_threshold', 0.3, 'float', 'Minimum trigram similarity for fuzzy search matches.'),
)


def seed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Flag = apps.get_model('core', 'FeatureFlag')
    for key, value, value_type, description in SETTINGS:
        Setting.objects.update_or_create(
            key=key, scope_type='global', scope_id=None,
            defaults={'value': value, 'value_type': value_type, 'description': description},
        )
    for key, description in (
        ('search', 'Search across a learner’s topics and entries.'),
        ('command_palette', 'Keyboard command palette for search and navigation.'),
    ):
        Flag.objects.update_or_create(key=key, defaults={
            'enabled': False, 'rollout': {}, 'description': description,
        })


def unseed(apps, schema_editor):
    apps.get_model('core', 'Setting').objects.filter(
        scope_type='global', scope_id__isnull=True,
        key__in=[row[0] for row in SETTINGS],
    ).delete()
    apps.get_model('core', 'FeatureFlag').objects.filter(key__in=['search', 'command_palette']).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0021_seed_version_history')]
    operations = [migrations.RunPython(seed, unseed)]
