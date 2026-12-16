"""Add explicit domain read and personal-action grants for the G1.7 sweep."""

from django.conf import settings
from django.db import migrations


PERMISSIONS = {
    'topic.view': 'View owned topics and their content.',
    'entry.view': 'View owned entries and their history.',
    'collection.view': 'View owned collections.',
    'bookmark.manage': 'Manage personal bookmarks.',
    'tag.manage': 'Create and organize personal tags.',
}


def seed_permissions(apps):
    Permission = apps.get_model('core', 'Permission')
    Role = apps.get_model('core', 'Role')

    grants = {
        codename: Permission.objects.update_or_create(
            codename=codename, defaults={'description': description},
        )[0]
        for codename, description in PERMISSIONS.items()
    }
    for name in ('owner', 'editor', 'viewer', 'moderator'):
        role = Role.objects.filter(name=name).first()
        if role is None:
            continue
        role.permissions.add(
            grants['topic.view'], grants['entry.view'], grants['collection.view'],
            grants['bookmark.manage'],
        )
        if name in ('owner', 'editor', 'moderator'):
            role.permissions.add(grants['tag.manage'])


def seed(apps, schema_editor):
    User = apps.get_model('auth', 'User')
    Role = apps.get_model('core', 'Role')
    RoleAssignment = apps.get_model('core', 'RoleAssignment')
    seed_permissions(apps)

    owner_role = Role.objects.filter(name='owner').first()
    if owner_role is None:
        return
    # Existing accounts predate signup-time assignment, so give unassigned
    # accounts the same user-scoped owner role as newly registered learners.
    for user in User.objects.filter(
        role_assignments__isnull=True,
    ).exclude(
        groups__role_assignments__isnull=False,
    ).distinct().only('pk').iterator():
        RoleAssignment.objects.get_or_create(
            role=owner_role, user_id=user.pk, scope_type='global', scope_id=None,
        )


def unseed(apps, schema_editor):
    Permission = apps.get_model('core', 'Permission')
    roles = apps.get_model('core', 'Role').objects.filter(
        name__in=('owner', 'editor', 'viewer', 'moderator'),
    )
    permissions = Permission.objects.filter(codename__in=PERMISSIONS)
    for role in roles:
        role.permissions.remove(*permissions)
    permissions.delete()
    # Keep the explicit legacy owner assignments on rollback: removing these
    # rows could revoke access that the migration repaired for an existing user.


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0026_seed_entry_templates'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [migrations.RunPython(seed, unseed)]
