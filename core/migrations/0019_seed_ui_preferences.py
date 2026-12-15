"""Seed global fallback values for the account preference controls."""

from django.db import migrations


DEFAULTS = (
    ('ui.theme', 'system', 'Default color theme preference.'),
    ('ui.language', 'en', 'Default interface language.'),
    ('ui.timezone', 'UTC', 'Default IANA time zone.'),
    ('ui.density', 'comfortable', 'Default interface density.'),
)


def seed_preferences(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    for key, value, description in DEFAULTS:
        Setting.objects.update_or_create(
            key=key,
            scope_type='global',
            scope_id=None,
            defaults={
                'value': value,
                'value_type': 'str',
                'description': description,
            },
        )


def unseed_preferences(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Setting.objects.filter(
        key__in=[key for key, _, _ in DEFAULTS],
        scope_type='global',
        scope_id__isnull=True,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0018_seed_editor_limits')]
    operations = [migrations.RunPython(seed_preferences, unseed_preferences)]
