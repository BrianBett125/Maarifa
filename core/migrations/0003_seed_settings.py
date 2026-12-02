"""Phase 7a: seed the initial global ``Setting`` rows.

Each phase seeds the settings it introduces (plan §"Seeding"). Phase 7a seeds
the three values the product reads before any other phase exists; later phases
add their own rows in their own migrations.
"""

from django.db import migrations

SEED_SETTINGS = [
    {
        'key': 'media.max_upload_mb',
        'value': 10,
        'value_type': 'int',
        'description': 'Maximum size, in megabytes, of a single user upload.',
    },
    {
        'key': 'search.page_size',
        'value': 20,
        'value_type': 'int',
        'description': 'Number of results shown on one page of search results.',
    },
    {
        'key': 'search.snippet_length',
        'value': 200,
        'value_type': 'int',
        'description': (
            'Approximate length, in characters, of a highlighted search snippet.'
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
        ('core', '0002_setting'),
    ]

    operations = [
        migrations.RunPython(seed_settings, unseed_settings),
    ]
