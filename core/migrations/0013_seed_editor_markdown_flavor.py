"""Phase 13: seed the ``editor.markdown_flavor`` setting.

The Markdown flavor is a ``Setting`` so an operator switches the render pipeline
without a deploy (plan §1.4). The row is seeded at the default flavor -- the same
value ``core.rendering.DEFAULT_FLAVOR`` carries -- so a fresh database and an
empty row behave identically.
"""

from django.db import migrations

SEED_SETTINGS = [
    {
        'key': 'editor.markdown_flavor',
        'value': 'gfm',
        'value_type': 'str',
        'description': (
            "Markdown flavor for rendering entry bodies: 'commonmark' "
            "(baseline) or 'gfm' (tables, fenced code, highlighted code)."
        ),
    },
]


def seed_settings(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    for row in SEED_SETTINGS:
        Setting.objects.update_or_create(
            key=row['key'],
            scope_type='global',
            scope_id=None,
            defaults={
                'value': row['value'],
                'value_type': row['value_type'],
                'description': row['description'],
            },
        )


def unseed_settings(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Setting.objects.filter(
        scope_type='global',
        scope_id__isnull=True,
        key__in=[row['key'] for row in SEED_SETTINGS],
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0012_auditrecord'),
    ]

    operations = [
        migrations.RunPython(seed_settings, unseed_settings),
    ]
