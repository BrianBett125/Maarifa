from django.db import migrations


CAPABILITIES = (
    'summarize', 'explain', 'categorize', 'recommend', 'quiz', 'cards',
    'gaps', 'objectives', 'embed', 'grade',
)
PERMISSION = ('llm.costs.view', 'View aggregated AI usage and cost reports.')
LIVE_SETTING = 'ai.eval.live'
SCHEDULE = {
    'name': 'ai.quality_eval',
    'task': 'services.llm.tasks.run_ai_quality_evals',
    'minute': '0', 'hour': '3', 'day_of_month': '*', 'month_of_year': '*',
    'day_of_week': '*', 'enabled': True,
    'description': 'Nightly offline capability contract evaluation and regression gate.',
}


def seed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Setting.objects.get_or_create(
        key=LIVE_SETTING, scope_type='global', scope_id=None,
        defaults={
            'value': False, 'value_type': 'bool',
            'description': 'Use the local model runtime for nightly AI quality probes; disabled runs the offline contract gate only.',
        },
    )
    for capability in CAPABILITIES:
        Setting.objects.get_or_create(
            key=f'ai.eval.threshold.{capability}', scope_type='global', scope_id=None,
            defaults={
                'value': 1.0, 'value_type': 'float',
                'description': f'Minimum offline golden-contract score for {capability}.',
            },
        )
    Permission = apps.get_model('core', 'Permission')
    permission, _ = Permission.objects.get_or_create(codename=PERMISSION[0], defaults={'description': PERMISSION[1]})
    role, _ = apps.get_model('core', 'Role').objects.get_or_create(
        name='ai-operator', defaults={'description': 'May view aggregated AI cost and usage reports.'},
    )
    role.permissions.add(permission)
    apps.get_model('core', 'ScheduleConfig').objects.get_or_create(
        name=SCHEDULE['name'], defaults={key: value for key, value in SCHEDULE.items() if key != 'name'},
    )


def unseed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Setting.objects.filter(
        key=LIVE_SETTING, scope_type='global', scope_id=None,
        value=False, value_type='bool',
    ).delete()
    for capability in CAPABILITIES:
        Setting.objects.filter(
            key=f'ai.eval.threshold.{capability}', scope_type='global', scope_id=None,
            value=1.0, value_type='float',
        ).delete()
    operator = apps.get_model('core', 'Role').objects.filter(
        name='ai-operator', description='May view aggregated AI cost and usage reports.',
    ).first()
    permission = apps.get_model('core', 'Permission').objects.filter(codename=PERMISSION[0]).first()
    if operator and permission:
        operator.permissions.remove(permission)
    apps.get_model('core', 'Role').objects.filter(
        name='ai-operator', description='May view aggregated AI cost and usage reports.',
        assignments__isnull=True,
    ).delete()
    if permission and not permission.roles.exists():
        permission.delete()
    apps.get_model('core', 'ScheduleConfig').objects.filter(
        name=SCHEDULE['name'], task=SCHEDULE['task'], enabled=True,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0038_g44_ai_learning_support')]
    operations = [migrations.RunPython(seed, unseed)]
