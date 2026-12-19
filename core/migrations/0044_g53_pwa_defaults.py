from django.db import migrations


def seed(apps, schema_editor):
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    Setting = apps.get_model('core', 'Setting')
    for key, description in (
        ('pwa', 'Installable application shell.'),
        ('offline_mode', 'Offline reading and sync.'),
    ):
        FeatureFlag.objects.update_or_create(
            key=key,
            defaults={'enabled': False, 'rollout': {}, 'description': description},
        )
    defaults = (
        (
            'pwa.cache_version', 1, 'int',
            'Offline static cache version.',
        ),
        (
            'pwa.offline_entries', 20, 'int',
            'Maximum recent entries saved for offline reading.',
        ),
        (
            'ui.data_light', False, 'bool',
            'Reduce nonessential downloads and prefetching.',
        ),
    )
    for key, value, value_type, description in defaults:
        Setting.objects.update_or_create(
            key=key,
            scope_type='global',
            scope_id=None,
            defaults={
                'value': value,
                'value_type': value_type,
                'is_secret': False,
                'description': description,
            },
        )

class Migration(migrations.Migration):
    dependencies = [('core', '0043_g52_portability_defaults')]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
