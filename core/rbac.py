"""Pure RBAC logic (plan §1.4, Phase 10).

Authorization is grants in the database, never ``is_staff``. This module holds
the part of that decision that is deterministic and free of ORM access, so the
storage contract (``core.models``), the read path (``core.config.has``), and the
workflow guards that consult them all share one definition and the permission
matrix is cheap to test exhaustively:

* ``GrantScope`` -- whether an assignment applies everywhere or within one space.
* ``scope_matches`` -- whether an assignment's scope applies to a given space.

Keeping this out of ``core.models`` lets ``core.config`` import it without
importing a model, the same split ``core.flags`` and ``core.workflows`` provide.
"""

from django.db import models


class GrantScope(models.TextChoices):
    """Where a role assignment applies (plan §1.4)."""

    GLOBAL = 'global', 'Global'
    SPACE = 'space', 'Space'


# The subject fields a ``RoleAssignment`` may name. Exactly one is set: a grant
# is to a user or to a group, never both and never neither. Enforced by a check
# constraint and repeated in ``RoleAssignment.clean`` for a clear admin message.
SUBJECT_FIELDS = ('user', 'group')


def scope_matches(scope_type, scope_id, space_id):
    """Whether a grant scoped ``(scope_type, scope_id)`` applies when the
    authority question names ``space_id``.

    A global grant applies everywhere, so it matches whatever space -- or none --
    the question names. A space grant applies only to its own space, so a
    space-scoped moderator cannot act in another space.

    ``space_id`` is ``None`` when the question is not about a space (for example
    "does this user hold ``topic.publish`` anywhere"). Only a global grant
    applies then: a space grant is invisible outside its space. This is the rule
    that keeps authority scoped, and it is the one both the read path and the
    tests decide through.
    """
    if scope_type == GrantScope.GLOBAL:
        return True
    if space_id is None:
        return False
    return scope_id == space_id


def assign_owner_role(user):
    """Give a newly registered account its own-content permissions."""
    from .models import Role, RoleAssignment

    owner = Role.objects.filter(name='owner').first()
    if owner is None:
        return None
    assignment, _ = RoleAssignment.objects.get_or_create(
        role=owner,
        user=user,
        scope_type=GrantScope.GLOBAL,
        scope_id=None,
    )
    return assignment


def ensure_owner_role(user):
    """Bootstrap legacy private accounts on their first write after RBAC ships."""
    from django.db.models import Q

    from .models import RoleAssignment

    assignments = RoleAssignment.objects.filter(Q(user=user) | Q(group__in=user.groups.all()))
    if assignments.exists():
        return None
    return assign_owner_role(user)


__all__ = [
    'GrantScope', 'SUBJECT_FIELDS', 'assign_owner_role', 'ensure_owner_role',
    'scope_matches',
]
