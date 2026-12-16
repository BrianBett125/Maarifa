from django.db import migrations


def seed(apps, schema_editor):
    apps.get_model('core', 'FeatureFlag').objects.update_or_create(
        key='onboarding',
        defaults={
            'enabled': False,
            'rollout': {},
            'description': 'First-run checklist and sample learning topic.',
        },
    )


def unseed(apps, schema_editor):
    apps.get_model('core', 'FeatureFlag').objects.filter(key='onboarding').delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0026_seed_entry_templates')]
    operations = [migrations.RunPython(seed, unseed)]
