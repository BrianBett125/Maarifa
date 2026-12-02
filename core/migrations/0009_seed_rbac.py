"""Phase 10: seed the V1.1 roles and permissions.

Authorization is grants in the database (plan §1.4), so the roles the platform
ships -- owner, editor, viewer, moderator -- and the permission codenames they
grant are rows here, not constants in code. An operator redefines what a role
grants in the admin with no deploy. No assignments are seeded: a grant is to a
specific user or group and is created by the system or an operator, never by the
migration.

``viewer`` is seeded with no permissions on purpose: reading is scoped by
ownership in V1.1, not by a permission, so a viewer is the "authenticated but not
a writer" baseline. When a read permission is introduced it is granted to this
role, not to a new one.
"""

from django.db import migrations

# Every permission codename the domain checks. A workflow guard names one of
# these (plan §1.4); ``core.config.has`` resolves who holds it.
PERMISSIONS = [
    ('topic.publish', 'Publish or advance a topic past draft.'),
    ('topic.edit', 'Edit a topic.'),
    ('topic.delete', 'Delete a topic.'),
    ('entry.create', 'Create an entry.'),
    ('entry.edit', 'Edit an entry.'),
    ('entry.delete', 'Delete an entry.'),
    ('space.moderate', 'Moderate a space.'),
]

# Each role's permission codenames. ``viewer`` is deliberately empty (see the
# module docstring).
ROLES = [
    {
        'name': 'owner',
        'description': 'Full control of their own content.',
        'permissions': [
            'topic.publish',
            'topic.edit',
            'topic.delete',
            'entry.create',
            'entry.edit',
            'entry.delete',
        ],
    },
    {
        'name': 'editor',
        'description': 'Create and edit content, but not delete.',
        'permissions': [
            'topic.publish',
            'topic.edit',
            'entry.create',
            'entry.edit',
        ],
    },
    {
        'name': 'viewer',
        'description': 'Read-only baseline; reading is by ownership in V1.1.',
        'permissions': [],
    },
    {
        'name': 'moderator',
        'description': 'Moderate a space and unblock content.',
        'permissions': [
            'space.moderate',
            'topic.publish',
            'entry.edit',
        ],
    },
]


def seed_rbac(apps, schema_editor):
    Permission = apps.get_model('core', 'Permission')
    Role = apps.get_model('core', 'Role')

    permissions = {}
    for codename, description in PERMISSIONS:
        permission, _ = Permission.objects.update_or_create(
            codename=codename, defaults={'description': description}
        )
        permissions[codename] = permission

    for spec in ROLES:
        role, _ = Role.objects.update_or_create(
            name=spec['name'], defaults={'description': spec['description']}
        )
        role.permissions.set(permissions[codename] for codename in spec['permissions'])


def unseed_rbac(apps, schema_editor):
    Role = apps.get_model('core', 'Role')
    Permission = apps.get_model('core', 'Permission')
    Role.objects.filter(name__in=[spec['name'] for spec in ROLES]).delete()
    # Deleting a permission also clears it from every role's M2M (cascade).
    Permission.objects.filter(
        codename__in=[codename for codename, _ in PERMISSIONS]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_permission_role_roleassignment'),
    ]

    operations = [
        migrations.RunPython(seed_rbac, unseed_rbac),
    ]
