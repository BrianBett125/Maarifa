from django.db import migrations


def seed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Flag = apps.get_model('core', 'FeatureFlag')
    Schedule = apps.get_model('core', 'ScheduleConfig')
    Template = apps.get_model('core', 'NotificationTemplate')
    Setting.objects.update_or_create(key='reports.weekly_send_day', scope_type='global', scope_id=None, defaults={'value': 'sunday', 'value_type': 'str', 'description': 'Local weekday for weekly report delivery.'})
    Flag.objects.update_or_create(key='weekly_reports', defaults={'enabled': True, 'rollout': {}})
    Schedule.objects.update_or_create(name='analytics.weekly_report', defaults={'task': 'analytics.tasks.generate_weekly_reports', 'minute': '0', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*', 'enabled': True, 'description': 'Check hourly for users in their weekly report window.'})
    Template.objects.filter(key='report.weekly').update(is_active=True)


def unseed(apps, schema_editor):
    apps.get_model('core', 'Setting').objects.filter(key='reports.weekly_send_day', scope_type='global', scope_id__isnull=True).delete()
    apps.get_model('core', 'FeatureFlag').objects.filter(key='weekly_reports').update(enabled=False)
    apps.get_model('core', 'ScheduleConfig').objects.filter(name='analytics.weekly_report').update(enabled=False)
    apps.get_model('core', 'NotificationTemplate').objects.filter(key='report.weekly').update(is_active=False)


class Migration(migrations.Migration):
    dependencies = [('analytics', '0003_report'), ('core', '0031_g24_notification_defaults')]
    operations = [migrations.RunPython(seed, unseed)]
