from django.db import migrations


def seed(apps, schema_editor):
    Permission = apps.get_model('core', 'Permission')
    Role = apps.get_model('core', 'Role')
    permission, _ = Permission.objects.update_or_create(
        codename='collection.manage',
        defaults={'description': 'Create and organize personal collections.'},
    )
    owner = Role.objects.filter(name='owner').first()
    if owner:
        owner.permissions.add(permission)


def unseed(apps, schema_editor):
    apps.get_model('core', 'Permission').objects.filter(codename='collection.manage').delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0024_seed_collection_limits')]
    operations = [migrations.RunPython(seed, unseed)]
