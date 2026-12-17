from django.db import migrations


FLAGS = {
    'streaks': 'Learner streaks and milestone timeline.',
    'goals': 'Learner created study goals.',
}
SETTINGS = {
    'analytics.streak_grace_hours': (6, 'int', 'Hours to allow completion of today before a streak pauses.'),
    'analytics.streak_rest_days_per_week': (1, 'int', 'Rest days allowed per local calendar week.'),
    'analytics.milestones': ({'streak_days': [7, 30, 100], 'total_minutes': [600, 3000]}, 'json', 'Milestone thresholds checked against learner aggregates.'),
    'goals.default_daily_minutes': (30, 'int', 'Daily minutes target created for new learners.'),
    'goals.max_per_user': (10, 'int', 'Maximum number of goals per learner.'),
}


def seed(apps, schema_editor):
    Flag = apps.get_model('core', 'FeatureFlag')
    Setting = apps.get_model('core', 'Setting')
    for key, description in FLAGS.items():
        Flag.objects.update_or_create(key=key, defaults={'enabled': False, 'rollout': {}, 'description': description})
    for key, (value, value_type, description) in SETTINGS.items():
        Setting.objects.update_or_create(
            key=key, scope_type='global', scope_id=None,
            defaults={'value': value, 'value_type': value_type, 'description': description},
        )


def unseed(apps, schema_editor):
    apps.get_model('core', 'FeatureFlag').objects.filter(key__in=FLAGS).delete()
    apps.get_model('core', 'Setting').objects.filter(key__in=SETTINGS, scope_type='global', scope_id__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0029_g22_dashboard_flags')]
    operations = [migrations.RunPython(seed, unseed)]
