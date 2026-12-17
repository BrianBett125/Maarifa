from django.db import migrations


FLAGS = {
    'dashboard': 'Private learner dashboard with aggregate-backed study totals.',
    'progress_charts': 'Activity charts and topic progress visualizations.',
}


def seed_flags(apps, schema_editor):
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    for key, description in FLAGS.items():
        FeatureFlag.objects.update_or_create(
            key=key,
            defaults={'enabled': False, 'rollout': {}, 'description': description},
        )


def unseed_flags(apps, schema_editor):
    apps.get_model('core', 'FeatureFlag').objects.filter(key__in=FLAGS).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0028_merge_20261216_2309')]
    operations = [migrations.RunPython(seed_flags, unseed_flags)]
