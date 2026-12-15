"""Seed manual-tag limits and the dark-by-default tags flag."""

from django.db import migrations


def seed_tags(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    for key, value, description in (
        ('tags.max_per_item', 10, 'Maximum tags assigned to one topic or entry.'),
        ('tags.max_length', 40, 'Maximum normalized tag name length.'),
    ):
        Setting.objects.update_or_create(
            key=key, scope_type='global', scope_id=None,
            defaults={'value': value, 'value_type': 'int', 'description': description},
        )
    FeatureFlag.objects.update_or_create(
        key='tags',
        defaults={
            'enabled': False,
            'rollout': {},
            'description': 'Manual tags and tag filtering for topics and entries.',
        },
    )


def unseed_tags(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    Setting.objects.filter(
        scope_type='global', scope_id__isnull=True,
        key__in=['tags.max_per_item', 'tags.max_length'],
    ).delete()
    FeatureFlag.objects.filter(key='tags').delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0016_seed_trash')]
    operations = [migrations.RunPython(seed_tags, unseed_tags)]
