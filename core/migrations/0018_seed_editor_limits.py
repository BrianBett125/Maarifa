"""Seed the editor's body-size and local-draft debounce limits."""

from django.db import migrations


def seed_editor_limits(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    for key, value, description in (
        ('editor.max_chars', 200000, 'Maximum Markdown characters accepted by the editor.'),
        ('editor.autosave_seconds', 5, 'Seconds between local editor draft saves.'),
    ):
        Setting.objects.update_or_create(
            key=key, scope_type='global', scope_id=None,
            defaults={'value': value, 'value_type': 'int', 'description': description},
        )


def unseed_editor_limits(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Setting.objects.filter(
        scope_type='global', scope_id__isnull=True,
        key__in=['editor.max_chars', 'editor.autosave_seconds'],
    ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0017_seed_tags')]
    operations = [migrations.RunPython(seed_editor_limits, unseed_editor_limits)]
