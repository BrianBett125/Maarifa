"""Seed the operator-controlled per-entry internal-link limit."""
from django.db import migrations


def seed(apps, schema_editor):
    apps.get_model('core', 'Setting').objects.update_or_create(
        key='links.max_per_entry', scope_type='global', scope_id=None,
        defaults={
            'value': 200,
            'value_type': 'int',
            'description': 'Maximum internal links extracted from one entry.',
        },
    )


def unseed(apps, schema_editor):
    apps.get_model('core', 'Setting').objects.filter(
        key='links.max_per_entry', scope_type='global', scope_id__isnull=True,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0022_seed_search')]
    operations = [migrations.RunPython(seed, unseed)]
