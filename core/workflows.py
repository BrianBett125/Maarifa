"""Pure workflow-definition logic (plan §1.4, Phase 9a).

A state machine -- its states and its transitions -- is stored as rows, not as an
``if status == ...`` chain, so an operator can redefine an entity's lifecycle
without a deploy. This module holds the parts of that contract that are pure and
free of ORM access, so ``core.models`` (the write path) and, in Phase 9b,
``core.config.workflow_for`` (the read path) can share one definition of a valid
workflow without importing one another -- the same split ``core.values`` and
``core.flags`` provide for settings and feature flags.

What lives here now:

* ``WorkflowEntity`` -- the entity types a workflow can govern.
* ``validate_guard`` -- the write-time gate for a transition's ``guard`` JSON:
  a guard names a permission, a role, or a condition, and never carries code.
"""

from django.db import models


class WorkflowEntity(models.TextChoices):
    """The entity type a ``WorkflowDefinition`` governs (plan §1.4).

    The same set the plan names: a lifecycle is attached to one of these, and
    ``Topic``/``Entry`` are the two V1.1 seeds. The rest are declared now because
    the field is a fixed enumeration, not a value an operator changes.
    """

    TOPIC = 'topic', 'Topic'
    ENTRY = 'entry', 'Entry'
    LESSON = 'lesson', 'Lesson'
    ROADMAP = 'roadmap', 'Roadmap'
    TASK = 'task', 'Task'


# The only keys a guard object may carry (plan §1.4). A guard is data: it names
# a role, a permission codename, or a structured condition, and the Phase 9b
# evaluator reads it -- there is no branch of Python behind it. A typo such as
# "premission" is a write error rather than a rule that silently never fires.
GUARD_KEYS = frozenset({'role', 'permission', 'condition'})

# The guard keys whose value is a single name rather than a structure.
_GUARD_NAME_KEYS = ('role', 'permission')


def validate_guard(guard):
    """Raise ``ValueError`` unless ``guard`` is a valid transition guard.

    ``{}`` is valid and means "no guard" -- the transition is always allowed.
    ``None`` is not: the stored column is a non-null JSON object, so a
    programmatic writer must pass ``{}`` rather than ``None``. This is the single
    definition of a valid guard: ``WorkflowTransition.clean`` calls it at write
    time, and the admin and any programmatic writer share the gate.

    A guard key with an explicit ``None`` value (``{"permission": None}``) is
    accepted and means "no such guard", matching how a null rollout percentage
    reads as absent. The Phase 9b evaluator must apply the same rule -- treat a
    null-valued key as unset -- or a stored null will misfire; ``{}`` remains the
    canonical encoding of "always allowed".
    """
    if not isinstance(guard, dict):
        raise ValueError('guard must be a JSON object')

    unknown = set(guard) - GUARD_KEYS
    if unknown:
        raise ValueError(f'unknown guard fields: {", ".join(sorted(unknown))}')

    for name in _GUARD_NAME_KEYS:
        value = guard.get(name)
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'guard {name!r} must be a non-empty string')

    condition = guard.get('condition')
    if condition is not None and not isinstance(condition, dict):
        raise ValueError('guard condition must be a JSON object')


__all__ = ['GUARD_KEYS', 'WorkflowEntity', 'validate_guard']
