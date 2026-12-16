from django.db import migrations


def seed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    for key, value, description in (
        ('collections.max_depth', 4, 'Maximum collection nesting depth.'),
        ('collections.max_items', 500, 'Maximum items in one collection.'),
    ):
        Setting.objects.update_or_create(
            key=key, scope_type='global', scope_id=None,
            defaults={'value': value, 'value_type': 'int', 'description': description},
        )


def unseed(apps, schema_editor):
    apps.get_model('core', 'Setting').objects.filter(
        scope_type='global', scope_id__isnull=True,
        key__in=['collections.max_depth', 'collections.max_items'],
    ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0023_seed_internal_links')]
    operations = [migrations.RunPython(seed, unseed)]
