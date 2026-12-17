from django.db import migrations


def seed(apps, schema_editor):
    Flag = apps.get_model('core', 'FeatureFlag')
    Setting = apps.get_model('core', 'Setting')
    Flag.objects.update_or_create(
        key='study_schedules',
        defaults={
            'enabled': True,
            'rollout': {},
            'description': 'Generate and track study schedules for roadmaps.',
        },
    )
    Setting.objects.update_or_create(
        key='paths.default_schedule', scope_type='global', scope_id=None,
        defaults={
            'value': {'days': [0, 1, 2, 3, 4], 'minutes_per_day': 45},
            'value_type': 'json',
            'description': 'Default available weekdays and study minutes per day.',
        },
    )


def unseed(apps, schema_editor):
    apps.get_model('core', 'Setting').objects.filter(
        key='paths.default_schedule', scope_type='global', scope_id__isnull=True,
    ).delete()
    apps.get_model('core', 'FeatureFlag').objects.filter(key='study_schedules').delete()


class Migration(migrations.Migration):
    dependencies = [('paths', '0004_studyschedule_scheduleitem_and_more')]
    operations = [migrations.RunPython(seed, unseed)]
