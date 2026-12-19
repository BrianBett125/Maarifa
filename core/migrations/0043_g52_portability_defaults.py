from django.db import migrations


FLAGS = {
    'exports': 'Private learner data export and expiring downloads.',
    'imports': 'Validated dry-run data import.',
}
SETTINGS = {
    'exports.formats': (['json', 'markdown', 'pdf'], 'json', 'Export formats offered to learners.'),
    'exports.max_mb': (200, 'int', 'Maximum generated export size in megabytes.'),
    'exports.link_ttl_minutes': (30, 'int', 'Lifetime of signed export download links.'),
    'imports.max_mb': (100, 'int', 'Maximum uploaded import size in megabytes.'),
    'imports.max_entries': (20000, 'int', 'Maximum number of files in an import archive.'),
}


def seed(apps, schema_editor):
    Flag = apps.get_model('core', 'FeatureFlag')
    Setting = apps.get_model('core', 'Setting')
    Schedule = apps.get_model('core', 'ScheduleConfig')
    for key, description in FLAGS.items():
        Flag.objects.update_or_create(key=key, defaults={
            'enabled': False, 'rollout': {}, 'description': description,
        })
    for key, (value, value_type, description) in SETTINGS.items():
        Setting.objects.update_or_create(key=key, scope_type='global', scope_id=None, defaults={
            'value': value, 'value_type': value_type, 'is_secret': False, 'description': description,
        })
    Schedule.objects.update_or_create(name='portability.cleanup', defaults={
        'task': 'portability.tasks.purge_expired_files',
        'minute': '0', 'hour': '4', 'day_of_month': '*', 'month_of_year': '*',
        'day_of_week': '*', 'enabled': True,
        'description': 'Delete expired exports and abandoned import previews.',
    })


def unseed(apps, schema_editor):
    apps.get_model('core', 'FeatureFlag').objects.filter(key__in=FLAGS).delete()
    apps.get_model('core', 'Setting').objects.filter(
        key__in=SETTINGS, scope_type='global', scope_id=None,
    ).delete()
    apps.get_model('core', 'ScheduleConfig').objects.filter(
        name='portability.cleanup', task='portability.tasks.purge_expired_files',
    ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0042_g51_api_defaults')]
    operations = [migrations.RunPython(seed, unseed)]
