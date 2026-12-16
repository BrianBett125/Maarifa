"""Shared account role setup for learner-view authorization tests."""

import pytest


@pytest.fixture(autouse=True)
def grant_owner_permissions_to_view_test_user(request, restore_seeded_rbac_catalog):
    """Model the default account grant on tests that use the ``user`` fixture."""
    if 'user' not in request.fixturenames:
        return
    from core.models import Role, RoleAssignment

    user = request.getfixturevalue('user')
    role = Role.objects.filter(name='owner').first()
    if role is not None:
        RoleAssignment.objects.get_or_create(
            role=role, user=user, scope_type='global', scope_id=None
        )
