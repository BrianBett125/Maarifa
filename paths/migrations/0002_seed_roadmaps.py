from django.db import migrations


STATES = (
    ('Not started', True, False, 0),
    ('In progress', False, False, 1),
    ('Done', False, True, 2),
)
TRANSITIONS = (
    ('Not started', 'In progress', 'Start'),
    ('In progress', 'Done', 'Mark done'),
)


def seed(apps, schema_editor):
    Definition = apps.get_model('core', 'WorkflowDefinition')
    State = apps.get_model('core', 'WorkflowState')
    Transition = apps.get_model('core', 'WorkflowTransition')
    Flag = apps.get_model('core', 'FeatureFlag')
    Setting = apps.get_model('core', 'Setting')

    for key, entity, description in (
        ('roadmap', 'roadmap', 'A learner roadmap lifecycle.'),
        ('lesson', 'lesson', 'A roadmap lesson lifecycle.'),
    ):
        workflow, _ = Definition.objects.update_or_create(
            key=key, defaults={'entity': entity, 'version': 1, 'description': description}
        )
        states = {}
        for name, initial, terminal, order in STATES:
            states[name], _ = State.objects.update_or_create(
                workflow=workflow, name=name,
                defaults={'is_initial': initial, 'is_terminal': terminal, 'order': order},
            )
        for source, target, label in TRANSITIONS:
            Transition.objects.update_or_create(
                workflow=workflow, from_state=states[source], to_state=states[target],
                defaults={'label': label, 'guard': {}},
            )

    Flag.objects.update_or_create(
        key='roadmaps', defaults={'enabled': True, 'rollout': {}, 'description': 'Learning roadmaps and prerequisite tracking.'}
    )
    for key, value, value_type, description in (
        ('paths.max_lessons_per_module', 100, 'int', 'Maximum lessons in one roadmap module.'),
        ('paths.default_lesson_minutes', 30, 'int', 'Default estimate for a new roadmap lesson.'),
    ):
        Setting.objects.update_or_create(
            key=key, scope_type='global', scope_id=None,
            defaults={'value': value, 'value_type': value_type, 'description': description},
        )


def unseed(apps, schema_editor):
    apps.get_model('core', 'Setting').objects.filter(
        key__in=['paths.max_lessons_per_module', 'paths.default_lesson_minutes'],
        scope_type='global', scope_id__isnull=True,
    ).delete()
    apps.get_model('core', 'FeatureFlag').objects.filter(key='roadmaps').delete()
    apps.get_model('core', 'WorkflowDefinition').objects.filter(key__in=['roadmap', 'lesson']).delete()


class Migration(migrations.Migration):
    dependencies = [('paths', '0001_initial')]
    operations = [migrations.RunPython(seed, unseed)]
