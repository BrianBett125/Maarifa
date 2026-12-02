"""Pure workflow logic: guard evaluation and the state-machine value objects
(plan §1.4, Phases 9a-9b).

A state machine -- its states and its transitions -- is stored as rows, not as an
``if status == ...`` chain, so an operator can redefine an entity's lifecycle
without a deploy. This module holds the parts of that contract that are pure and
free of ORM access, so ``core.models`` (the write path) and
``core.config.workflow_for`` (the read path) share one definition of a valid
workflow and one guard evaluator without importing one another -- the same split
``core.values`` and ``core.flags`` provide for settings and feature flags.

What lives here:

* ``WorkflowEntity`` -- the entity types a workflow can govern.
* ``validate_guard`` -- the write-time gate for a transition's ``guard`` JSON.
* ``evaluate_guard`` / ``evaluate_condition`` -- the read-time decision: does a
  guard allow this actor, given this context?
* ``Machine``, with its ``State`` and ``Edge`` records -- an assembled workflow
  that decides which moves are allowed.
* ``workflow_cache_key`` -- the one Redis key an assembled workflow is cached
  under, cleared by every workflow write.

Guards are data, never code. A guard names a role, a permission codename, or a
structured condition; the evaluator reads it. ``condition`` is a small, closed
grammar (see ``evaluate_condition``), not a general rules engine -- the plan's
guardrail against reimplementing the application in data.
"""

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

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


# ---------------------------------------------------------------------------
# Cache key
# ---------------------------------------------------------------------------


def workflow_cache_key(entity):
    """The Redis key for one entity's assembled workflow.

    ``core.config.workflow_for`` caches the ``WorkflowDefinition`` row with its
    states and transitions under this key, so the state machine is read without
    queries after the first call. A write to a definition, state, or transition
    clears precisely this key (see the ``save``/``delete`` hooks in
    ``core.models``), so an operator redefining a lifecycle takes effect with no
    deploy and no cache flush.
    """
    return f'core.config.workflow:{entity}'


# ---------------------------------------------------------------------------
# Guard evaluation (read time)
# ---------------------------------------------------------------------------

# The operators the closed condition grammar allows. A condition compares one
# field of the caller's context to a value; there is no nesting and no boolean
# composition, deliberately -- the plan forbids a general rules engine. A
# malformed or unevaluable condition denies, never allows.
CONDITION_OPS = frozenset({'equals', 'not_equals', 'in', 'not_in'})
_CONDITION_KEYS = CONDITION_OPS | {'field'}


def evaluate_condition(condition, context):
    """Whether ``condition`` holds against ``context`` (a mapping). Pure.

    Grammar: ``{"field": <name>, <op>: <value>}`` with exactly one ``<op>`` from
    :data:`CONDITION_OPS`. The field's value is ``context[<name>]``.

    * ``equals`` / ``not_equals`` -- compare ``context[field]`` to ``value``.
    * ``in`` / ``not_in`` -- ``value`` is a list; membership of ``context[field]``.

    A missing field, an unknown operator, more than one operator, a non-mapping
    ``context``, or an ``in``/``not_in`` with a non-list value all return
    ``False``: an unevaluable guard denies rather than allows.
    """
    if not isinstance(condition, dict) or not isinstance(context, dict):
        return False
    ops = [key for key in condition if key in CONDITION_OPS]
    if set(condition) - _CONDITION_KEYS or len(ops) != 1:
        return False
    name = condition.get('field')
    if not isinstance(name, str) or not name or name not in context:
        return False
    actual = context[name]
    operator = ops[0]
    expected = condition[operator]
    if operator == 'equals':
        return actual == expected
    if operator == 'not_equals':
        return actual != expected
    if not isinstance(expected, list):
        return False
    return actual in expected if operator == 'in' else actual not in expected


@runtime_checkable
class Policy(Protocol):
    """The authorization port a role/permission guard is judged against.

    ``can`` answers "does the acting user hold this permission codename?" and
    ``has_role`` "does the acting user hold this role?". Phase 10 wires the
    ``has(user, codename, space)`` grant table here. Until then a caller passes a
    policy or the role/permission guards deny, which is how the engine fails
    closed before RBAC exists -- the same stance ``core.flags`` takes for a
    roles rollout.
    """

    def can(self, permission):  # pragma: no cover - protocol
        ...

    def has_role(self, role):  # pragma: no cover - protocol
        ...


@dataclass(frozen=True)
class GuardDecision:
    """A guard's verdict: whether the move is allowed, and why (for the trail)."""

    allowed: bool
    reason: str


def evaluate_guard(guard, *, policy=None, context=None):
    """Whether ``guard`` allows this actor. Pure.

    ``None`` or ``{}`` is open -- no guard, always allowed. Otherwise the guard
    must be a JSON object whose keys are all from :data:`GUARD_KEYS`, and every
    key present with a non-null value must hold: a ``condition`` is evaluated
    against ``context``, a ``permission``/``role`` against ``policy``. A
    role/permission guard with no ``policy`` denies, so a guard the engine cannot
    check fails closed. A null-valued key reads as absent, matching
    ``validate_guard``.

    A guard written outside ``validate_guard`` (a hand edit, raw SQL, a bulk
    writer that skips ``full_clean``) is judged here too, because this read path
    is the one gate every writer passes through: a non-object, or an object with
    a key outside :data:`GUARD_KEYS` (a typo such as ``premission``), denies
    rather than falling open. ``None`` and ``{}`` are the only open values, so a
    falsy non-object such as ``[]`` or ``0`` denies too.
    """
    if guard is None or guard == {}:
        return GuardDecision(True, 'no guard')
    if not isinstance(guard, dict):
        # A guard that is not an object names a restriction we cannot read, so it
        # denies rather than falling open to everyone. ``guard == {}`` above is
        # the one equality that opens; every other falsy value (``[]``, ``0``,
        # ``''``) falls through to here and denies.
        return GuardDecision(False, 'guard is not a JSON object')

    unknown = set(guard) - GUARD_KEYS
    if unknown:
        # ``validate_guard`` rejects an unknown key at write time. Enforcing it
        # here too means a row that skipped that gate still fails closed: a
        # misspelled ``premission`` is a restriction, not an open door.
        return GuardDecision(
            False, f'unknown guard fields: {", ".join(sorted(unknown))}'
        )

    condition = guard.get('condition')
    if condition is not None and not evaluate_condition(condition, context or {}):
        return GuardDecision(False, 'condition not satisfied')

    permission = guard.get('permission')
    if permission is not None and (policy is None or not policy.can(permission)):
        return GuardDecision(False, f'permission {permission!r} not held')

    role = guard.get('role')
    if role is not None and (policy is None or not policy.has_role(role)):
        return GuardDecision(False, f'role {role!r} not held')

    return GuardDecision(True, 'allowed')


# ---------------------------------------------------------------------------
# The assembled machine (a value object, not a model)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class State:
    """One state of an assembled machine (a row snapshot, not a model)."""

    name: str
    is_initial: bool = False
    is_terminal: bool = False
    order: int = 0


@dataclass(frozen=True)
class Edge:
    """One transition: a label and the guard that must pass to take it."""

    from_name: str
    to_name: str
    label: str = ''
    guard: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Machine:
    """An assembled workflow: its states and edges, ready to decide moves.

    Built from rows by ``core.config.workflow_for`` and kept pure here so the
    decision logic is testable without the database. Names, not model instances,
    identify states, so a machine is a value object.
    """

    entity: str
    key: str
    version: int
    states: tuple
    edges: tuple

    @property
    def initial(self):
        """The workflow's initial state, or ``None`` if it has none."""
        for state in self.states:
            if state.is_initial:
                return state
        return None

    def state(self, name):
        """The :class:`State` named ``name``, or ``None``."""
        for state in self.states:
            if state.name == name:
                return state
        return None

    def edge(self, from_name, to_name):
        """The :class:`Edge` from ``from_name`` to ``to_name``, or ``None``."""
        for edge in self.edges:
            if edge.from_name == from_name and edge.to_name == to_name:
                return edge
        return None

    def out_edges(self, from_name):
        """Every edge leaving ``from_name``."""
        return tuple(edge for edge in self.edges if edge.from_name == from_name)

    def is_terminal(self, name):
        """Whether ``name`` is a terminal state (a finished state, no way out).

        Reads the stored ``is_terminal`` flag. ``decide`` and ``allowed`` refuse
        to leave a state so marked, so the flag is authoritative rather than
        descriptive: even a row that defines an edge out of a terminal state
        (written past ``full_clean``) cannot be taken.
        """
        state = self.state(name)
        return bool(state and state.is_terminal)

    def _resolve(self, from_name):
        """``from_name``, or the initial state's name when it is ``None``."""
        if from_name is not None:
            return from_name
        initial = self.initial
        return initial.name if initial is not None else None

    def decide(self, from_name, to_name, *, policy=None, context=None):
        """Whether a move from ``from_name`` to ``to_name`` is allowed.

        ``from_name`` may be ``None`` to mean the workflow's initial state, where
        an entity with no state yet starts. A move with no defined edge is denied
        before any guard runs, so an entity only moves along its transitions. A
        terminal state has no way out: a move from one is denied even if some edge
        is defined, which keeps ``is_terminal`` an enforced invariant rather than
        a label.
        """
        source = self._resolve(from_name)
        if source is None:
            return GuardDecision(False, 'workflow has no initial state')
        if self.is_terminal(source):
            return GuardDecision(False, f'{source} is a terminal state')
        edge = self.edge(source, to_name)
        if edge is None:
            return GuardDecision(False, f'no transition {source} -> {to_name}')
        return evaluate_guard(edge.guard, policy=policy, context=context)

    def allowed(self, from_name, *, policy=None, context=None):
        """The edges leaving ``from_name`` whose guard allows this actor."""
        source = self._resolve(from_name)
        if source is None or self.is_terminal(source):
            return ()
        return tuple(
            edge
            for edge in self.out_edges(source)
            if evaluate_guard(edge.guard, policy=policy, context=context).allowed
        )


__all__ = [
    'CONDITION_OPS',
    'Edge',
    'GUARD_KEYS',
    'GuardDecision',
    'Machine',
    'Policy',
    'State',
    'WorkflowEntity',
    'evaluate_condition',
    'evaluate_guard',
    'validate_guard',
    'workflow_cache_key',
]
