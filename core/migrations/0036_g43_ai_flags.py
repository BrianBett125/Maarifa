from django.db import migrations


def seed(apps, schema_editor):
    Flag = apps.get_model('core', 'FeatureFlag')
    Setting = apps.get_model('core', 'Setting')
    for key, description in (
        ('ai_tagging', 'AI tag suggestions for learner review.'),
        ('ai_quizzes', 'AI generated quizzes and grading.'),
    ):
        Flag.objects.get_or_create(
            key=key,
            defaults={'enabled': False, 'rollout': {}, 'description': description},
        )
    Setting.objects.get_or_create(
        key='ai.quiz_default_count', scope_type='global', scope_id=None,
        defaults={
            'value': 5, 'value_type': 'int',
            'description': 'Default question count for AI generated quizzes.',
        },
    )


def unseed(apps, schema_editor):
    Flag = apps.get_model('core', 'FeatureFlag')
    Setting = apps.get_model('core', 'Setting')
    Flag.objects.filter(key__in=['ai_tagging', 'ai_quizzes'], enabled=False, rollout={}).delete()
    Setting.objects.filter(
        key='ai.quiz_default_count', scope_type='global', scope_id=None, value=5,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0035_g42_ai_defaults')]
    operations = [migrations.RunPython(seed, unseed)]
