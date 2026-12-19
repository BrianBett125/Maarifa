from django.db import migrations

FLAGS = {
    'tasks': 'Owner-scoped learner tasks governed by the task workflow.',
    'pomodoro': 'Server-timed focus and break sessions.',
    'calendar': 'Private revocable iCalendar feeds.',
}
SETTINGS = (
    ('pomodoro.default_minutes', 25, 'int', 'Default focus session duration.'),
    ('pomodoro.break_minutes', 5, 'int', 'Short break duration after a focus session.'),
    ('pomodoro.long_break_minutes', 15, 'int', 'Long break duration after four focus sessions.'),
    ('pomodoro.max_minutes', 120, 'int', 'Maximum server-recorded focus session duration.'),
)


def seed(apps, schema_editor):
    Flag = apps.get_model('core', 'FeatureFlag')
    Setting = apps.get_model('core', 'Setting')
    for key, description in FLAGS.items():
        Flag.objects.get_or_create(key=key, defaults={'enabled': False, 'rollout': {}, 'description': description})
    for key, value, value_type, description in SETTINGS:
        Setting.objects.get_or_create(key=key, scope_type='global', scope_id=None, defaults={'value': value, 'value_type': value_type, 'description': description})
    Definition = apps.get_model('core', 'WorkflowDefinition')
    State = apps.get_model('core', 'WorkflowState')
    Edge = apps.get_model('core', 'WorkflowTransition')
    workflow, _ = Definition.objects.get_or_create(key='task', defaults={'entity': 'task', 'version': 1, 'description': 'Task progress: Todo to Doing to Done.'})
    states = {}
    for order, (name, initial, terminal) in enumerate([('Todo', True, False), ('Doing', False, False), ('Done', False, True)]):
        states[name], _ = State.objects.get_or_create(workflow=workflow, name=name, defaults={'is_initial': initial, 'is_terminal': terminal, 'order': order})
    for source, target, label in [('Todo', 'Doing', 'Start'), ('Doing', 'Todo', 'Pause'), ('Doing', 'Done', 'Complete'), ('Done', 'Doing', 'Reopen')]:
        Edge.objects.get_or_create(workflow=workflow, from_state=states[source], to_state=states[target], defaults={'label': label})
    apps.get_model('core', 'ScheduleConfig').objects.get_or_create(name='productivity.pomodoro_sweep', defaults={'task': 'productivity.tasks.sweep_pomodoros', 'minute': '*/5', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*', 'enabled': True, 'description': 'Close focus sessions that exceeded the configured server duration cap.'})


def unseed(apps, schema_editor):
    apps.get_model('core', 'ScheduleConfig').objects.filter(name='productivity.pomodoro_sweep', task='productivity.tasks.sweep_pomodoros').delete()
    apps.get_model('core', 'WorkflowDefinition').objects.filter(key='task', entity='task').delete()
    apps.get_model('core', 'FeatureFlag').objects.filter(key__in=FLAGS, enabled=False, rollout={}).delete()
    apps.get_model('core', 'Setting').objects.filter(key__in=[row[0] for row in SETTINGS], scope_type='global', scope_id__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [('productivity', '0001_initial'), ('core', '0047_g55_seed_sw_notifications')]
    operations = [migrations.RunPython(seed, unseed)]
