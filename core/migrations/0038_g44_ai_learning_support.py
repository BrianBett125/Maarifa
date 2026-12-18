from django.db import migrations


FLAGS = {
    'ai_recommendations': 'Personal study recommendations from learner-owned content.',
    'ai_gap_analysis': 'Evidence-backed knowledge gaps from learner assessment history.',
    'ai_objectives': 'AI-suggested and manually managed learning objectives.',
}
SETTINGS = {
    'ai.recommendation_count': (5, 'int', 'Maximum active study recommendations shown to a learner.'),
    'ai.gap_severity_threshold': (0.6, 'float', 'Minimum evidence score required to show a knowledge gap.'),
    'ai.model_rates': ({}, 'json', 'Per-model USD prices per million input and output tokens; estimates stay unset until configured.'),
    'ai.cost_budget_usd': (0.0, 'float', 'Optional rolling 30-day AI cost budget in USD; zero disables alerts.'),
    'ai.cost_alert_fraction': (0.8, 'float', 'Fraction of the configured AI cost budget that triggers an alert.'),
}


def seed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Flag = apps.get_model('core', 'FeatureFlag')
    for key, (value, value_type, description) in SETTINGS.items():
        Setting.objects.get_or_create(
            key=key, scope_type='global', scope_id=None,
            defaults={'value': value, 'value_type': value_type, 'description': description},
        )
    for key, description in FLAGS.items():
        Flag.objects.get_or_create(
            key=key, defaults={'enabled': False, 'rollout': {}, 'description': description},
        )


def unseed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Flag = apps.get_model('core', 'FeatureFlag')
    for key, (value, value_type, description) in SETTINGS.items():
        Setting.objects.filter(
            key=key, scope_type='global', scope_id=None, value=value,
            value_type=value_type, description=description,
        ).delete()
    for key, description in FLAGS.items():
        Flag.objects.filter(key=key, enabled=False, rollout={}, description=description).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0037_g43_ai_grading_capability')]
    operations = [migrations.RunPython(seed, unseed)]
