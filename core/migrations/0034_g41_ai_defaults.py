from django.db import migrations


SETTINGS = (
    ('ai.daily_call_budget', 50, 'int', 'Daily uncached model calls per learner.'),
    ('ai.burst_per_min', 5, 'int', 'Maximum uncached model calls per learner per minute.'),
    ('ai.context_max_chars', 12000, 'int', 'Maximum input characters passed to a model capability.'),
    ('ai.model', 'opus', 'str', 'Local Claude Code model alias for text generation.'),
    ('ai.enabled_capabilities', [
        'summarize', 'explain', 'categorize', 'recommend', 'quiz',
        'cards', 'gaps', 'objectives', 'embed',
    ], 'json', 'Capabilities available when the global AI feature flag is enabled.'),
)
FLAG = ('ai', 'Local AI capabilities routed through Claude Code and local embeddings.')


def seed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Flag = apps.get_model('core', 'FeatureFlag')
    for key, value, value_type, description in SETTINGS:
        Setting.objects.get_or_create(
            key=key, scope_type='global', scope_id=None,
            defaults={
                'value': value, 'value_type': value_type,
                'description': description,
            },
        )
    Flag.objects.get_or_create(
        key=FLAG[0],
        defaults={'enabled': False, 'rollout': {}, 'description': FLAG[1]},
    )


def unseed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    for key, value, value_type, description in SETTINGS:
        Setting.objects.filter(
            key=key, scope_type='global', scope_id=None, value=value,
            value_type=value_type, description=description,
        ).delete()
    apps.get_model('core', 'FeatureFlag').objects.filter(
        key=FLAG[0], enabled=False, rollout={}, description=FLAG[1],
    ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0033_g36_quiz_defaults')]
    operations = [migrations.RunPython(seed, unseed)]
