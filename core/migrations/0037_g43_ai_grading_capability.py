from django.db import migrations


def add_grade_capability(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    setting = Setting.objects.filter(
        key='ai.enabled_capabilities', scope_type='global', scope_id=None,
    ).first()
    if setting and isinstance(setting.value, list) and 'grade' not in setting.value:
        setting.value = [*setting.value, 'grade']
        setting.save(update_fields=['value'])


def remove_grade_capability(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    setting = Setting.objects.filter(
        key='ai.enabled_capabilities', scope_type='global', scope_id=None,
    ).first()
    if setting and isinstance(setting.value, list):
        setting.value = [value for value in setting.value if value != 'grade']
        setting.save(update_fields=['value'])


class Migration(migrations.Migration):
    dependencies = [('core', '0036_g43_ai_flags')]
    operations = [migrations.RunPython(add_grade_capability, remove_grade_capability)]
