"""Phase 8: seed the six V1.1 feature flags, all off.

The flags exist so each feature can be dark-launched and killed without a
deploy: flipping ``enabled`` in the admin turns the feature on for everyone, and
``rollout`` narrows it to a percentage or a named audience. Seeding them off
means the code that reads them ships inert until an operator turns one on.
"""

from django.db import migrations

SEED_FLAGS = [
    {
        'key': 'rich_editor',
        'description': 'WYSIWYG editor for writing entries.',
    },
    {
        'key': 'attachments',
        'description': 'Attach files and images to an entry.',
    },
    {
        'key': 'bookmarks',
        'description': 'Save and revisit topics or entries.',
    },
    {
        'key': 'internal_links',
        'description': 'Link between entries with [[...]] syntax.',
    },
    {
        'key': 'collections',
        'description': 'Group topics into named collections.',
    },
    {
        'key': 'version_history',
        'description': 'Browse and restore prior versions of an entry.',
    },
]


def seed_flags(apps, schema_editor):
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    for row in SEED_FLAGS:
        FeatureFlag.objects.update_or_create(
            key=row['key'],
            defaults={
                'enabled': False,
                'rollout': {},
                'description': row['description'],
            },
        )


def unseed_flags(apps, schema_editor):
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    FeatureFlag.objects.filter(
        key__in=[row['key'] for row in SEED_FLAGS]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0004_featureflag'),
    ]

    operations = [
        migrations.RunPython(seed_flags, unseed_flags),
    ]
