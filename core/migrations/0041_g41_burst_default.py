from django.db import migrations


SETTING_KEY = 'ai.burst_per_min'


def raise_default(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    row = Setting.objects.filter(
        key=SETTING_KEY, scope_type='global', scope_id=None,
        value_type='int', value=5,
    ).first()
    if row:
        row.value = 6
        row.save(update_fields=['value'])


def restore_default(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    row = Setting.objects.filter(
        key=SETTING_KEY, scope_type='global', scope_id=None,
        value_type='int', value=6,
    ).first()
    if row:
        row.value = 5
        row.save(update_fields=['value'])


class Migration(migrations.Migration):
    dependencies = [('core', '0040_g44_ai_quality_thresholds')]
    operations = [migrations.RunPython(raise_default, restore_default)]
