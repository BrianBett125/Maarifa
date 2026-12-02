"""Phase 9a: seed the ``topic`` and ``entry`` workflows.

Each entity's lifecycle -- draft -> in progress -> reviewing -> mastered -- is a
``WorkflowDefinition`` row with its states and transitions, so a later phase can
move an entity along it and an operator can redefine it without a deploy (plan
§1.4). These are the two V1.1 lifecycles the plan names. The transitions carry no
guard because the RBAC permissions a guard would name do not exist until
Phase 10; an empty guard means "always allowed".
"""

from django.db import migrations

# The states every seeded lifecycle shares, in display order. ``is_initial``
# marks where a new entity starts; ``is_terminal`` marks the finished state.
STATES = [
    {'name': 'Draft', 'is_initial': True, 'is_terminal': False, 'order': 0},
    {'name': 'In progress', 'is_initial': False, 'is_terminal': False, 'order': 1},
    {'name': 'Reviewing', 'is_initial': False, 'is_terminal': False, 'order': 2},
    {'name': 'Mastered', 'is_initial': False, 'is_terminal': True, 'order': 3},
]

# The allowed moves, as (from_state, to_state, label) over the states above.
TRANSITIONS = [
    ('Draft', 'In progress', 'Start'),
    ('In progress', 'Reviewing', 'Submit for review'),
    ('Reviewing', 'In progress', 'Send back'),
    ('Reviewing', 'Mastered', 'Master'),
]

# The two V1.1 lifecycles, one per entity.
WORKFLOWS = [
    {
        'key': 'topic',
        'entity': 'topic',
        'description': 'A topic lifecycle: idea to mastery.',
    },
    {
        'key': 'entry',
        'entity': 'entry',
        'description': 'An entry lifecycle: idea to mastery.',
    },
]


def seed_workflows(apps, schema_editor):
    WorkflowDefinition = apps.get_model('core', 'WorkflowDefinition')
    WorkflowState = apps.get_model('core', 'WorkflowState')
    WorkflowTransition = apps.get_model('core', 'WorkflowTransition')

    for spec in WORKFLOWS:
        definition, _ = WorkflowDefinition.objects.update_or_create(
            key=spec['key'],
            defaults={
                'entity': spec['entity'],
                'version': 1,
                'description': spec['description'],
            },
        )
        states = {}
        for row in STATES:
            state, _ = WorkflowState.objects.update_or_create(
                workflow=definition,
                name=row['name'],
                defaults={
                    'is_initial': row['is_initial'],
                    'is_terminal': row['is_terminal'],
                    'order': row['order'],
                },
            )
            states[row['name']] = state
        for from_name, to_name, label in TRANSITIONS:
            WorkflowTransition.objects.update_or_create(
                workflow=definition,
                from_state=states[from_name],
                to_state=states[to_name],
                defaults={'label': label},
            )


def unseed_workflows(apps, schema_editor):
    WorkflowDefinition = apps.get_model('core', 'WorkflowDefinition')
    # Deleting a definition cascades to its states and transitions.
    WorkflowDefinition.objects.filter(
        key__in=[spec['key'] for spec in WORKFLOWS]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0006_workflows'),
    ]

    operations = [
        migrations.RunPython(seed_workflows, unseed_workflows),
    ]
