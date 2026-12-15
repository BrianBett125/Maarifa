"""Seed attachment processing policy and orphan sweep cadence."""
from django.db import migrations


def seed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    ScheduleConfig = apps.get_model('core', 'ScheduleConfig')
    rows = [
        ('media.thumbnail_sizes', {'small': 256, 'medium': 1024}, 'json', 'Maximum square thumbnail dimensions.'),
        ('media.max_per_entry', 20, 'int', 'Maximum attachments on one entry.'),
    ]
    for key, value, value_type, description in rows:
        Setting.objects.update_or_create(key=key, scope_type='global', scope_id=None,
            defaults={'value': value, 'value_type': value_type, 'description': description})
    ScheduleConfig.objects.update_or_create(name='attachments.sweep', defaults={
        'task': 'learning_logs.tasks.sweep_pending_attachments', 'minute': '*/30',
        'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*',
        'enabled': True, 'description': 'Delete abandoned attachment uploads over 24 hours old.'})
    Attachment = apps.get_model('learning_logs', 'Attachment')
    Attachment.objects.filter(status='pending').update(status='ready', scan_verdict='legacy_unverified')


def unseed(apps, schema_editor):
    apps.get_model('core', 'Setting').objects.filter(key__in=['media.thumbnail_sizes', 'media.max_per_entry']).delete()
    apps.get_model('core', 'ScheduleConfig').objects.filter(name='attachments.sweep').delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0019_seed_ui_preferences'), ('learning_logs', '0013_attachment_alt_text_attachment_height_and_more')]
    operations = [migrations.RunPython(seed, unseed)]
