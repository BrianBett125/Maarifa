from django.db import migrations


THRESHOLDS = {
    'ai.eval.threshold.recommendation_relevance': (
        0.8, 'Minimum labeled recommendation relevance F1 for G4.4 live evals.',
    ),
    'ai.eval.threshold.gap_agreement': (
        0.7, 'Minimum labeled knowledge-gap agreement F1 for G4.4 live evals.',
    ),
    'ai.eval.threshold.objectives_quality': (
        0.85, 'Minimum objective concept coverage and actionability score for G4.4 live evals.',
    ),
}


def seed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    for key, (value, description) in THRESHOLDS.items():
        Setting.objects.get_or_create(
            key=key, scope_type='global', scope_id=None,
            defaults={'value': value, 'value_type': 'float', 'description': description},
        )


def unseed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    for key, (value, description) in THRESHOLDS.items():
        Setting.objects.filter(
            key=key, scope_type='global', scope_id=None, value=value,
            value_type='float', description=description,
        ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0039_g45_ai_operations')]
    operations = [migrations.RunPython(seed, unseed)]
