from django.db import migrations

FLAGS = {
    'rest_api': 'Versioned REST API and API tokens.',
}
SETTINGS = {
    'api.rate_limit_per_min': (120, 'Per-user API request limit per minute.'),
    'auth.login_attempts_per_min': (10, 'Failed login attempts per minute before temporary lockout.'),
    'auth.lockout_minutes': (15, 'Login lockout duration in minutes.'),
}


def seed(apps, schema_editor):
    Permission = apps.get_model('core', 'Permission')
    Role = apps.get_model('core', 'Role')
    FeatureFlag = apps.get_model('core', 'FeatureFlag')
    Setting = apps.get_model('core', 'Setting')
    for key, description in FLAGS.items():
        FeatureFlag.objects.update_or_create(key=key, defaults={
            'enabled': False, 'rollout': {}, 'description': description,
        })
    permission, _ = Permission.objects.update_or_create(
        codename='api.token.create', defaults={'description': 'Create and revoke personal API tokens.'}
    )
    owner = Role.objects.filter(name='owner').first()
    if owner:
        owner.permissions.add(permission)
    deck_permission, _ = Permission.objects.update_or_create(
        codename='deck.manage', defaults={'description': 'Create and manage owned flashcard decks and cards.'}
    )
    for role in Role.objects.filter(name__in=('owner', 'editor')):
        role.permissions.add(deck_permission)
    for key, (value, description) in SETTINGS.items():
        Setting.objects.update_or_create(key=key, scope_type='global', scope_id=None,
            defaults={'value': value, 'value_type': 'int', 'is_secret': False,
                       'description': description})


def unseed(apps, schema_editor):
    apps.get_model('core', 'FeatureFlag').objects.filter(key__in=FLAGS).delete()
    apps.get_model('core', 'Setting').objects.filter(key__in=SETTINGS, scope_type='global', scope_id=None).delete()
    Permission = apps.get_model('core', 'Permission')
    permission = Permission.objects.filter(codename='api.token.create').first()
    owner = apps.get_model('core', 'Role').objects.filter(name='owner').first()
    if owner and permission:
        owner.permissions.remove(permission)
    deck_permission = Permission.objects.filter(codename='deck.manage').first()
    for role in apps.get_model('core', 'Role').objects.filter(name__in=('owner', 'editor')):
        if deck_permission:
            role.permissions.remove(deck_permission)
    Permission.objects.filter(codename__in=('api.token.create', 'deck.manage')).delete()


class Migration(migrations.Migration):
    dependencies = [('core', '0041_g41_burst_default')]
    operations = [migrations.RunPython(seed, unseed)]
