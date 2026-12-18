from django.db import migrations


FLAGS = {
    'ai_summaries': 'Generate cached summaries for owned learning entries.',
    'ai_assistant': 'Explain concepts using a learner selected topic or entry.',
}
SETTINGS = {
    'ai.summary_max_words': (150, 'int', 'Maximum words requested in an entry summary.'),
    'ai.assistant_max_tokens': (800, 'int', 'Approximate output token budget for one-turn explanations.'),
}


def seed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    for key, (value, value_type, description) in SETTINGS.items():
        Setting.objects.get_or_create(
            key=key,
            scope_type='global',
            scope_id=None,
            defaults={'value': value, 'value_type': value_type, 'description': description},
        )
    for key, description in FLAGS.items():
        FeatureFlag.objects.get_or_create(
            key=key,
            defaults={'enabled': False, 'rollout': {}, 'description': description},
        )


def unseed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    for key, (value, value_type, description) in SETTINGS.items():
        Setting.objects.filter(
            key=key,
            scope_type='global',
            scope_id=None,
            value=value,
            value_type=value_type,
            description=description,
        ).delete()
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    for key, description in FLAGS.items():
        FeatureFlag.objects.filter(
            key=key, enabled=False, rollout={}, description=description,
        ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0034_g41_ai_defaults')]
    operations = [migrations.RunPython(seed, unseed)]
