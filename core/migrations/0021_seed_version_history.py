"""Seed the entry history retention policy."""

from django.db import migrations


def seed_versions_setting(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Setting.objects.update_or_create(
        key='versions.max_per_entry',
        scope_type='global',
        scope_id=None,
        defaults={
            'value': 50,
            'value_type': 'int',
            'description': 'Maximum retained revisions per entry; pinned and first versions are protected.',
        },
    )


def unseed_versions_setting(apps, schema_editor):
    apps.get_model('core', 'Setting').objects.filter(
        key='versions.max_per_entry', scope_type='global', scope_id__isnull=True
    ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0020_seed_attachment_processing')]
    operations = [migrations.RunPython(seed_versions_setting, unseed_versions_setting)]
