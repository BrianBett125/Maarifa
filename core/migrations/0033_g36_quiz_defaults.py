from django.db import migrations


FLAGS = {
    'quizzes': 'Create, manage, and take manual quizzes.',
    'self_assessment': 'Record confidence and see deterministic needs-review evidence.',
}
PERMISSIONS = {
    'quiz.view': 'View owned quizzes and attempts.',
    'quiz.manage': 'Create and manage owned quizzes.',
    'self_assessment.manage': 'Record confidence for owned learning content.',
}


def seed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    Permission = apps.get_model('core', 'Permission')
    Role = apps.get_model('core', 'Role')

    Setting.objects.get_or_create(
        key='quizzes.max_questions', scope_type='global', scope_id=None,
        defaults={
            'value': 100, 'value_type': 'int',
            'description': 'Maximum number of questions in one quiz.',
        },
    )
    for key, description in FLAGS.items():
        FeatureFlag.objects.get_or_create(
            key=key,
            defaults={'enabled': False, 'rollout': {}, 'description': description},
        )

    permissions = {
        codename: Permission.objects.update_or_create(
            codename=codename, defaults={'description': description},
        )[0]
        for codename, description in PERMISSIONS.items()
    }
    for name, codes in {
        'owner': ('quiz.view', 'quiz.manage', 'self_assessment.manage'),
        'editor': ('quiz.view', 'quiz.manage', 'self_assessment.manage'),
        'viewer': ('quiz.view', 'self_assessment.manage'),
    }.items():
        role = Role.objects.filter(name=name).first()
        if role:
            role.permissions.add(*(permissions[code] for code in codes))


def unseed(apps, schema_editor):
    Setting = apps.get_model('core', 'Setting')
    Setting.objects.filter(
        key='quizzes.max_questions', scope_type='global', scope_id=None,
        value=100, value_type='int',
        description='Maximum number of questions in one quiz.',
    ).delete()
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    for key, description in FLAGS.items():
        FeatureFlag.objects.filter(
            key=key, enabled=False, rollout={}, description=description,
        ).delete()
    Permission = apps.get_model('core', 'Permission')
    permissions = Permission.objects.filter(codename__in=PERMISSIONS)
    for role in apps.get_model('core', 'Role').objects.filter(
        name__in=('owner', 'editor', 'viewer'),
    ):
        role.permissions.remove(*permissions)
    permissions.delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0032_g35_revision_reminders')]
    operations = [migrations.RunPython(seed, unseed)]
