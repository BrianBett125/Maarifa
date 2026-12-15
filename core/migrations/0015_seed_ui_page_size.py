"""Seed the shared list pagination settings introduced in G0.2."""

from django.db import migrations


ROWS = (
    ('ui.page_size', 20, 'Default number of rows shown in paginated lists.'),
    ('ui.page_size_max', 100, 'Maximum rows allowed per list page.'),
)


def seed_settings(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    for key, value, description in ROWS:
        Setting.objects.update_or_create(
            key=key,
            scope_type='global',
            scope_id=None,
            defaults={
                'value': value,
                'value_type': 'int',
                'description': description,
            },
        )


def unseed_settings(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Setting.objects.filter(
        scope_type='global', scope_id__isnull=True,
        key__in=[key for key, _, _ in ROWS],
    ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0014_seed_media_allowed_types')]
    operations = [migrations.RunPython(seed_settings, unseed_settings)]
