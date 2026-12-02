"""The one read path for configuration values (plan §1.4, Phase 7b).

``settings.get(key, scope=...)`` resolves a value with the platform's rules in
one place so no caller reimplements them:

* **precedence** -- the most specific scope wins, then global. Pass a
  ``User``/``Space`` instance, a ``ScopeRef``, or a sequence of them ordered
  most-specific first (``[user, space]`` gives user > space > global).
* **typing** -- the value is normalised against its ``value_type``, so a caller
  gets a real ``int``/``bool``/``dict`` and not whatever the JSONB column holds.
* **caching** -- one Redis entry per ``(key, scope)`` row, invalidated by
  ``Setting.save``/``delete`` so an admin edit takes effect with no deploy.
* **secrets** -- an undecryptable or type-invalid value is never returned. The
  read is audited and skips to the next scope, so a broken override degrades to
  the valid global row; only if every scope is unusable does the caller's
  ``default`` apply (or ``SettingValueError`` if none was given). A missing or
  malformed encryption key is a deployment fault and is raised, not swallowed.

A key with no row at any scope returns ``default`` (or raises
``SettingNotConfigured`` when none was given).

Phase 8 adds ``feature_enabled``: the same read path, one flag at a time. It
caches the ``FeatureFlag`` row, then delegates the per-subject decision to the
pure ``core.flags.evaluate`` -- a flag is off unless its master switch is on and
the subject falls inside its rollout.

Phase 9b adds ``workflow_for`` and ``transition``: the read path that assembles
an entity's ``WorkflowDefinition`` into a pure ``core.workflows.Machine`` (cached
like the others), and the guarded write that moves an entity's ``workflow_state``
along one of that machine's transitions.
"""

from django.core.cache import cache

from . import flags, workflows
from .audit import emit as audit_emit
from .crypto import SecretDecryptionError, decrypt
from .models import FeatureFlag, Setting, WorkflowDefinition, WorkflowState
from .values import ScopeType, normalize, setting_cache_key

# Distinguishes "caller passed no default" from "caller passed default=None".
_UNSET = object()

# Positive *and* negative results are cached, so an unresolved scope does not
# query the database on every request. A write invalidates the exact key it
# touches (see ``Setting.save``), so the TTL is only a safety net, not the
# mechanism that keeps the cache correct.
_CACHE_TIMEOUT = 300
_CACHE_MISS = '__core_config_missing__'


class SettingError(Exception):
    """Base class for configuration read failures."""


class SettingNotConfigured(SettingError, LookupError):
    """No row exists for the key at any scope and no default was supplied."""


class SettingValueError(SettingError, ValueError):
    """A row exists but its stored value is invalid and no default was given."""


class _BadValue(SettingError):
    """Internal: a present row whose value cannot be used, with the reason."""


class ScopeRef:
    """An explicit ``(scope_type, scope_id)`` for a scope with no model object.

    A ``User`` today or a ``Space`` in a later phase is named by passing the
    instance straight to :meth:`Settings.get`; this is for the rare caller that
    has only a type and an id (an integration job, a test).
    """

    __slots__ = ('scope_type', 'scope_id')

    def __init__(self, scope_type, scope_id):
        try:
            ScopeType(scope_type)
        except ValueError as exc:
            raise ValueError(f'unknown scope_type {scope_type!r}') from exc
        self.scope_type = scope_type
        self.scope_id = scope_id

    def __repr__(self):
        return f'ScopeRef({self.scope_type!r}, {self.scope_id!r})'


def _scope_spec(scope):
    """Return ``(scope_type, scope_id)`` for one scope object."""
    if isinstance(scope, ScopeRef):
        return scope.scope_type, scope.scope_id
    model_name = getattr(getattr(scope, '_meta', None), 'model_name', None)
    if model_name == 'user':
        return ScopeType.USER, scope.pk
    if model_name == 'space':
        return ScopeType.SPACE, scope.pk
    raise TypeError(
        'scope must be a User, a Space, a ScopeRef, or a sequence of those; '
        f'got {scope!r}'
    )


def _resolution_chain(scope):
    """The ordered ``(scope_type, scope_id)`` list to try, global last."""
    if scope is None:
        specs = []
    elif isinstance(scope, (list, tuple)):
        specs = [_scope_spec(item) for item in scope]
    else:
        specs = [_scope_spec(scope)]
    specs.append((ScopeType.GLOBAL, None))
    return specs


def _load_row(key, scope_type, scope_id):
    """The cached row for one scope as a plain dict, or ``None`` if absent.

    Caching the row (not a composed resolution) is what makes invalidation
    exact: ``Setting.save`` clears precisely this cache key, and a key with no
    row caches a miss so a read of an unset scope does not hit the database.
    """
    cache_key = setting_cache_key(key, scope_type, scope_id)
    cached = cache.get(cache_key)
    if cached == _CACHE_MISS:
        return None
    if cached is not None:
        return cached

    row = (
        Setting.objects.filter(key=key, scope_type=scope_type, scope_id=scope_id)
        .values('value', 'value_type', 'is_secret')
        .first()
    )
    cache.set(cache_key, row if row is not None else _CACHE_MISS, _CACHE_TIMEOUT)
    return row


def _coerce(row):
    """The typed, decrypted value of a cached row, or raise ``_BadValue``."""
    value = row['value']
    if row['is_secret']:
        try:
            value = decrypt(value)
        except SecretDecryptionError as exc:
            # A corrupt token is a data fault: treat it like any other unusable
            # value so the read can fall through to a broader scope.
            raise _BadValue(f'secret could not be decrypted: {exc}') from exc
        # ``ImproperlyConfigured`` (missing/malformed key) is deliberately not
        # caught: that is a deployment fault, not a bad row, and it must surface
        # rather than be laundered into a silent fallback.
    try:
        return normalize(value, row['value_type'])
    except ValueError as exc:
        raise _BadValue(str(exc)) from exc


def _scope_label(scope_type, scope_id):
    return f'{scope_type}:{scope_id}' if scope_id is not None else str(scope_type)


class Settings:
    """The accessor exposed as ``core.config.settings``."""

    def get(self, key, scope=None, *, default=_UNSET):
        """Resolve ``key`` at the most specific available scope.

        An unusable value (undecryptable secret, wrong type) at one scope is
        audited and skipped, so a broken override degrades to a valid broader
        row. See the module docstring for the full precedence, typing, caching,
        and fallback rules. Raises :class:`SettingNotConfigured` when no row
        exists and :class:`SettingValueError` when every row found is unusable,
        unless a ``default`` was supplied.
        """
        invalid = None
        for scope_type, scope_id in _resolution_chain(scope):
            row = _load_row(key, scope_type, scope_id)
            if row is None:
                continue
            try:
                return _coerce(row)
            except _BadValue as exc:
                # Audit and keep looking: a broken override must not shadow a
                # valid row at a broader scope. Only once the whole chain is
                # exhausted does the caller's default (or an error) apply.
                audit_emit(
                    'setting.read.invalid',
                    key=key,
                    scope=_scope_label(scope_type, scope_id),
                    error=str(exc),
                )
                invalid = (scope_type, scope_id, exc)
        if invalid is not None:
            return self._invalid(key, invalid, default)
        return self._missing(key, default)

    def invalidate(self, key, scope_type=ScopeType.GLOBAL, scope_id=None):
        """Drop the cached row for one ``(key, scope)``.

        Writes invalidate themselves (see ``Setting.save``); this is for a
        caller that changed a row outside the ORM or a test that wants to force
        a re-read.
        """
        cache.delete(setting_cache_key(key, scope_type, scope_id))

    def _invalid(self, key, invalid, default):
        # Reached only when every scope that held a row was unusable. Each such
        # scope was already audited in ``get``; this decides default vs. error.
        scope_type, scope_id, exc = invalid
        if default is _UNSET:
            raise SettingValueError(
                f'setting {key!r} at scope {_scope_label(scope_type, scope_id)} '
                f'holds an invalid value: {exc}'
            ) from exc
        return default

    def _missing(self, key, default):
        if default is _UNSET:
            raise SettingNotConfigured(
                f'setting {key!r} is not configured and no default was supplied'
            )
        return default


settings = Settings()


def _load_flag_row(key):
    """The cached ``FeatureFlag`` row as a plain dict, or ``None`` if absent.

    The row is cached, not the resolved boolean, for the same reason settings
    cache the row: invalidation is exact. ``FeatureFlag.save`` clears precisely
    this key, and the next read re-decides against the current time window, so a
    rollout that turns on at ``not_before`` does not stay off for a full TTL.
    """
    cache_key = flags.flag_cache_key(key)
    cached = cache.get(cache_key)
    if cached == _CACHE_MISS:
        return None
    if cached is not None:
        return cached

    row = FeatureFlag.objects.filter(key=key).values('enabled', 'rollout').first()
    cache.set(cache_key, row if row is not None else _CACHE_MISS, _CACHE_TIMEOUT)
    return row


def feature_enabled(key, user=None, space=None, *, default=False):
    """Whether the feature named ``key`` is on for this subject (plan §1.4).

    This is the one read path for feature flags, the counterpart to
    ``settings.get``. A flag is off unless a row exists and its master
    ``enabled`` switch is on; only then does ``rollout`` decide per subject. Pass
    a ``User`` and/or a ``Space`` instance as the subject.

    A key with no row returns ``default`` (``False``), so a flag that has not
    been turned on -- or seeded yet -- is off, which is why every V1.1 flag can
    ship dark. Pass ``default=True`` only for a feature that must be on when
    unconfigured.
    """
    row = _load_flag_row(key)
    if row is None:
        return default
    if not row['enabled']:
        return False
    return flags.evaluate(
        row['rollout'],
        key=key,
        user_id=getattr(user, 'pk', None),
        space_id=getattr(space, 'pk', None),
    )


# ---------------------------------------------------------------------------
# Workflows (Phase 9b)
# ---------------------------------------------------------------------------


class WorkflowError(Exception):
    """Base class for workflow read and transition failures."""


class WorkflowNotConfigured(WorkflowError, LookupError):
    """No usable workflow definition governs the entity.

    Raised when no ``WorkflowDefinition`` exists for the entity, or when the one
    that does has no initial state. A lifecycle with nowhere to start is a
    configuration fault the engine surfaces rather than silently doing nothing.
    """


class TransitionNotAllowed(WorkflowError):
    """A requested state move is not permitted by the workflow or its guards."""


def _normalize_entity(entity):
    """The entity as its canonical string, or ``ValueError`` if unknown.

    Accepts a ``WorkflowEntity`` member or its value, so a caller can pass
    either. A name outside the fixed enumeration is a programming error, not a
    missing row, so it raises ``ValueError`` rather than ``WorkflowNotConfigured``.
    """
    try:
        return workflows.WorkflowEntity(entity).value
    except ValueError as exc:
        raise ValueError(f'unknown workflow entity {entity!r}') from exc


def _select_definition(candidates, entity):
    """The default definition for ``entity`` among ``candidates`` (ordered by pk).

    The definition whose ``key`` equals the entity name is canonical -- the seed
    names the topic lifecycle ``topic``. Otherwise the oldest definition for the
    entity is used, so a second definition for one entity never makes the read
    ambiguous.
    """
    for definition in candidates:
        if definition.key == entity:
            return definition
    return candidates[0]


def _assemble_workflow_row(entity):
    """Read and flatten the entity's workflow into a cacheable dict, or ``None``.

    The row is a plain data snapshot, not a model graph, so it round-trips
    through the cache and ``workflow_for`` rebuilds a ``Machine`` without a
    query. Transitions whose endpoints are not states of this definition are
    dropped: ``full_clean`` blocks a cross-workflow edge, but a raw ``save`` can
    create one, and the engine validates the rows it resolves rather than
    trusting them (see ``WorkflowTransition``).
    """
    candidates = list(WorkflowDefinition.objects.filter(entity=entity).order_by('pk'))
    if not candidates:
        return None
    definition = _select_definition(candidates, entity)

    states = list(definition.states.order_by('order', 'name'))
    transitions = definition.transitions.select_related('from_state', 'to_state')

    return {
        'definition_id': definition.pk,
        'key': definition.key,
        'entity': definition.entity,
        'version': definition.version,
        'states': [
            {
                'name': state.name,
                'is_initial': state.is_initial,
                'is_terminal': state.is_terminal,
                'order': state.order,
            }
            for state in states
        ],
        'edges': [
            {
                'from': transition.from_state.name,
                'to': transition.to_state.name,
                'label': transition.label,
                'guard': transition.guard,
            }
            for transition in transitions
            # Both endpoints must be states of *this* definition. ``full_clean``
            # blocks a cross-workflow edge, but a raw ``save`` can create one, and
            # the endpoint is matched by ``workflow_id``, not by name: two
            # workflows share state names (both seeds have an "In progress"), so a
            # name check would let a foreign edge through as a duplicate.
            if transition.from_state.workflow_id == definition.pk
            and transition.to_state.workflow_id == definition.pk
        ],
    }


def _load_workflow_row(entity):
    """The cached assembled workflow row for ``entity``, or ``None`` if absent."""
    cache_key = workflows.workflow_cache_key(entity)
    cached = cache.get(cache_key)
    if cached == _CACHE_MISS:
        return None
    if cached is not None:
        return cached

    row = _assemble_workflow_row(entity)
    cache.set(cache_key, row if row is not None else _CACHE_MISS, _CACHE_TIMEOUT)
    return row


def _machine_from_row(row):
    """Rebuild the pure ``Machine`` from a cached assembled row."""
    states = tuple(
        workflows.State(
            name=state['name'],
            is_initial=state['is_initial'],
            is_terminal=state['is_terminal'],
            order=state['order'],
        )
        for state in row['states']
    )
    edges = tuple(
        workflows.Edge(
            from_name=edge['from'],
            to_name=edge['to'],
            label=edge['label'],
            guard=edge['guard'],
        )
        for edge in row['edges']
    )
    return workflows.Machine(
        entity=row['entity'],
        key=row['key'],
        version=row['version'],
        states=states,
        edges=edges,
    )


def _require_workflow(entity):
    """The assembled row and machine for ``entity``, or raise ``WorkflowNotConfigured``."""
    row = _load_workflow_row(entity)
    if row is None:
        raise WorkflowNotConfigured(f'no workflow definition for entity {entity!r}')
    machine = _machine_from_row(row)
    if machine.initial is None:
        raise WorkflowNotConfigured(
            f'workflow {row["key"]!r} for entity {entity!r} has no initial state'
        )
    return row, machine


def workflow_for(entity, *, space=None):
    """The assembled state machine that governs ``entity`` (plan §1.4, Phase 9b).

    The one read path for workflows, the counterpart to ``settings.get`` and
    ``feature_enabled``. It resolves the entity's default ``WorkflowDefinition``
    (its states and transitions), caches it, and returns a
    ``core.workflows.Machine`` whose ``decide`` and ``allowed`` methods answer
    "may this actor make this move" without further database access.

    ``space`` is accepted so a caller can name the space an entity belongs to,
    the way ``feature_enabled`` takes one. Workflows are global in V1.1 (a
    definition is keyed by entity, not scoped), so a space does not change
    resolution yet; the parameter is reserved for the per-space lifecycles a
    later release may add, which keeps this signature stable when scoping lands.

    Raises ``ValueError`` for an entity outside the enumeration, and
    :class:`WorkflowNotConfigured` when no definition governs the entity or the
    definition has no initial state.
    """
    _, machine = _require_workflow(_normalize_entity(entity))
    return machine


def transition(instance, to_state, *, policy=None, context=None):
    """Move ``instance`` to ``to_state`` if its workflow allows it.

    The one write to an entity's ``workflow_state`` the engine sanctions, so a
    state only ever changes along a defined transition whose guard is satisfied.
    ``instance`` is any model carrying ``workflow_entity`` and a
    ``workflow_state`` FK (``Topic``, ``Entry``, and later ``Roadmap``/``Lesson``
    etc.). ``to_state`` is a state name or a ``WorkflowState`` row. ``policy``
    and ``context`` are forwarded to the guard evaluator; with no ``policy`` a
    permission or role guard fails closed, which is how the engine runs before
    Phase 10 wires the RBAC policy.

    An entity whose ``workflow_state`` is ``None`` sits at the workflow's initial
    state, which is where a new entity starts.

    Raises :class:`TransitionNotAllowed` when the move is not defined, its guard
    denies it, or the stored state belongs to another lifecycle, leaving the
    entity's state unchanged. On success it sets the FK, saves the instance, and
    returns the ``core.workflows.GuardDecision`` (whose ``reason`` explains the
    verdict for the trail). Every move leaves a trace: an audit event
    ``workflow.transition`` on success and ``workflow.transition.denied`` when
    the machine refuses it.
    """
    entity = getattr(instance, 'workflow_entity', None)
    if not entity:
        raise TypeError(
            f'{type(instance).__name__} is not workflow-governed; it has no '
            'workflow_entity'
        )
    row, machine = _require_workflow(_normalize_entity(entity))

    if isinstance(to_state, WorkflowState):
        if to_state.workflow_id != row['definition_id']:
            raise TransitionNotAllowed('target state belongs to another workflow')
        to_name = to_state.name
    else:
        to_name = str(to_state)

    current = instance.workflow_state
    if current is not None and current.workflow_id != row['definition_id']:
        raise TransitionNotAllowed('current state belongs to another workflow')

    from_name = current.name if current is not None else None
    # The state the entity actually leaves: an unset FK sits at the initial state.
    source = from_name if from_name is not None else (
        machine.initial.name if machine.initial is not None else None
    )
    decision = machine.decide(from_name, to_name, policy=policy, context=context)
    if not decision.allowed:
        audit_emit(
            'workflow.transition.denied',
            entity=entity,
            from_state=source,
            to_state=to_name,
            reason=decision.reason,
        )
        raise TransitionNotAllowed(decision.reason)

    instance.workflow_state = WorkflowState.objects.get(
        workflow_id=row['definition_id'], name=to_name
    )
    instance.save()
    audit_emit(
        'workflow.transition',
        entity=entity,
        from_state=source,
        to_state=to_name,
        reason=decision.reason,
    )
    return decision
