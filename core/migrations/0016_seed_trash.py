"""Seed the reversible trash configuration and daily purge schedule."""

from django.db import migrations


def seed_trash(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    ScheduleConfig = apps.get_model('core', 'ScheduleConfig')
    Setting.objects.update_or_create(
        key='trash.retention_days', scope_type='global', scope_id=None,
        defaults={
            'value': 30,
            'value_type': 'int',
            'description': 'Days deleted content remains recoverable before purge.',
        },
    )
    FeatureFlag.objects.update_or_create(
        key='trash',
        defaults={
            'enabled': False,
            'rollout': {},
            'description': 'View, restore, and permanently purge deleted content.',
        },
    )
    ScheduleConfig.objects.update_or_create(
        name='trash.purge',
        defaults={
            'task': 'learning_logs.tasks.purge_trash',
            'minute': '0',
            'hour': '3',
            'day_of_month': '*',
            'month_of_year': '*',
            'day_of_week': '*',
            'enabled': True,
            'description': 'Purge trashed topics, entries, and attachments past retention.',
        },
    )


def unseed_trash(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    ScheduleConfig = apps.get_model('core', 'ScheduleConfig')
    Setting.objects.filter(key='trash.retention_days', scope_type='global').delete()
    FeatureFlag.objects.filter(key='trash').delete()
    ScheduleConfig.objects.filter(name='trash.purge').delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0015_seed_ui_page_size')]
    operations = [migrations.RunPython(seed_trash, unseed_trash)]
