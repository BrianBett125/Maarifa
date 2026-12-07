"""Phase 16: seed the ``media.allowed_types`` setting.

The content-type allow-list for entry attachments is a ``Setting`` so an
operator narrows or widens it without a deploy (plan §1.4). Phase 7a already
seeded ``media.max_upload_mb``; this is the other half of the media policy. The
seeded value is the same list ``core.media.DEFAULT_ALLOWED_TYPES`` carries, so a
fresh database and an unset row behave identically -- a gate test pins the two
together so they cannot drift.
"""

from django.db import migrations

SEED_SETTINGS = [
    {
        'key': 'media.allowed_types',
        'value': [
            'image/png',
            'image/jpeg',
            'image/gif',
            'image/webp',
            'application/pdf',
            'text/plain',
            'text/markdown',
            'application/msword',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            'application/vnd.oasis.opendocument.text',
        ],
        'value_type': 'json',
        'description': (
            'Content types allowed for entry attachments (images, PDFs, and '
            'documents by default). A file whose type is not listed is rejected.'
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
        ('core', '0013_seed_editor_markdown_flavor'),
    ]

    operations = [
        migrations.RunPython(seed_settings, unseed_settings),
    ]
