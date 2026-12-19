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

Phase 10 adds ``has``/``has_role`` and ``policy_for``: the read path that resolves
a user's effective permissions through their role assignments, and the adapter
that lets a workflow guard ask those questions through the ``core.workflows.Policy``
port. Authorization is never cached -- a stale answer is a security hole -- so
these read the rows on every call.

Phase 11 adds ``notification_template`` and ``render_notification``: the read path
that resolves a ``NotificationTemplate`` row (cached, cleared by every template
write) and renders it against a context, so editing the wording changes the next
message with no deploy. An inactive template is treated as unconfigured.

Phase 13 adds ``render_markdown``: the read path that renders a Markdown body to
sanitized HTML with the flavor the ``editor.markdown_flavor`` ``Setting`` names,
so an operator switches between the baseline and GitHub-flavored pipelines with
no deploy. The pure renderer lives in ``core.rendering``.

Phase 16 adds ``allowed_media_types`` and ``max_upload_bytes``: the read path for
the two ``media.*`` ``Setting`` rows that bound an entry attachment -- the
allow-list of content types and the size ceiling -- so an operator raises the
limit or narrows the types with no deploy. The pure policy lives in
``core.media``.
"""

from django.contrib.auth.models import AbstractBaseUser
from django.core.cache import cache
from django.db.models import Q

from . import flags, media, notifications, rbac, rendering, workflows
from .audit import emit as audit_emit
from .crypto import SecretDecryptionError, decrypt
from .models import (
    FeatureFlag,
    NotificationTemplate,
    RoleAssignment,
    Setting,
    WorkflowDefinition,
    WorkflowState,
)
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

    def get_many(self, keys, scope=None, *, defaults=None):
        """Resolve several settings with one query for all uncached rows.

        Each row still uses the normal setting-row cache key, so model writes
        invalidate values read here exactly as they do for :meth:`get`. This is
        intended for request middleware that needs a small, fixed preference
        set without making one database round-trip per key.
        """
        keys = tuple(dict.fromkeys(keys))
        if not keys:
            return {}
        defaults = defaults or {}
        chain = _resolution_chain(scope)
        rows = {}
        pending = {}
        for key in keys:
            for scope_type, scope_id in chain:
                pair = (key, scope_type, scope_id)
                cache_key = setting_cache_key(key, scope_type, scope_id)
                cached = cache.get(cache_key)
                if cached == _CACHE_MISS:
                    rows[pair] = None
                elif cached is None:
                    pending[pair] = cache_key
                else:
                    rows[pair] = cached

        if pending:
            predicates = Q()
            for key, scope_type, scope_id in pending:
                predicates |= Q(
                    key=key, scope_type=scope_type, scope_id=scope_id
                )
            found = Setting.objects.filter(predicates).values(
                'key', 'scope_type', 'scope_id', 'value', 'value_type', 'is_secret'
            )
            for row in found:
                pair = (row['key'], row['scope_type'], row['scope_id'])
                value_row = {
                    'value': row['value'],
                    'value_type': row['value_type'],
                    'is_secret': row['is_secret'],
                }
                rows[pair] = value_row
                cache.set(pending[pair], value_row, _CACHE_TIMEOUT)
            for pair, cache_key in pending.items():
                if pair not in rows:
                    rows[pair] = None
                    cache.set(cache_key, _CACHE_MISS, _CACHE_TIMEOUT)

        resolved = {}
        for key in keys:
            invalid = None
            for scope_type, scope_id in chain:
                row = rows.get((key, scope_type, scope_id))
                if row is None:
                    continue
                try:
                    resolved[key] = _coerce(row)
                    break
                except _BadValue as exc:
                    audit_emit(
                        'setting.read.invalid',
                        key=key,
                        scope=_scope_label(scope_type, scope_id),
                        error=str(exc),
                    )
                    invalid = (scope_type, scope_id, exc)
            else:
                default = defaults.get(key, _UNSET)
                if invalid is not None:
                    resolved[key] = self._invalid(key, invalid, default)
                else:
                    resolved[key] = self._missing(key, default)
        return resolved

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


# ---------------------------------------------------------------------------
# RBAC (Phase 10)
# ---------------------------------------------------------------------------


def _is_authenticated_user(user):
    """Whether ``user`` can hold a grant at all.

    Nothing is granted to a subject that is not a saved, logged-in Django user.
    ``None`` and ``AnonymousUser`` fail the ``isinstance`` test, and an unsaved
    ``User`` (``pk is None``) is denied before any group lookup runs. The subject
    must be a real ``AbstractBaseUser``: ``is_authenticated`` alone is ``True`` on
    any object that merely claims it, and the read path would then raise on a
    subject with no ``groups`` rather than deny. Requiring the user type is what
    keeps an authorization call to a verdict -- never an exception -- for a bad
    subject, so it fails closed.
    """
    return (
        isinstance(user, AbstractBaseUser)
        and user.is_authenticated
        and user.pk is not None
    )


def _space_id(space):
    """The id a ``space`` names, tolerating a model instance, an int, or ``None``.

    There is no ``Space`` model until a later phase, so the read path accepts
    whatever carries the space's identity -- a model instance (``.pk``) or a bare
    integer id (a test, an integration job).
    """
    if space is None:
        return None
    return getattr(space, 'pk', space)


def _applicable_assignments(user, space_id):
    """The role ids whose assignment reaches ``space_id`` for ``user``.

    A user's grants are their own direct assignments plus the assignments of
    every group they belong to; the whole set is fetched in one query and each
    row is then tested with the pure :func:`core.rbac.scope_matches`, so the read
    path and the tests decide scope by the same rule. The row count per user is
    tiny, so deciding in Python is cheaper than pushing the rule into SQL.
    """
    rows = RoleAssignment.objects.filter(
        Q(user=user) | Q(group__in=user.groups.all())
    ).values('role_id', 'role__name', 'scope_type', 'scope_id')
    return [
        row
        for row in rows
        if rbac.scope_matches(row['scope_type'], row['scope_id'], space_id)
    ]


def has(user, codename, space=None):
    """Whether ``user`` holds the permission ``codename`` (plan §1.4, Phase 10).

    The one read path for authorization, the domain counterpart to Django's
    admin permissions -- domain code asks this, never ``user.is_staff``. A
    permission is held if any role assigned to the user (directly or through a
    group they belong to) grants it, where the assignment's scope reaches the
    question:

    * a global grant applies whatever ``space`` is (or is not) named;
    * a space grant applies only when ``space`` names its space.

    Pass a ``Space`` instance or its id as ``space``; with none, only global
    grants count. ``None`` and anonymous users hold nothing. The rows are read on
    every call -- authorization is not cached -- so a revoked grant takes effect
    on the next check.
    """
    return has_all(user, (codename,), space=space)


def _permission_query(user, codenames, space):
    space_id = _space_id(space)
    assignments = RoleAssignment.objects.filter(
        Q(user_id=user.pk) | Q(group__user__pk=user.pk)
    )
    if space_id is None:
        assignments = assignments.filter(scope_type=rbac.GrantScope.GLOBAL)
    else:
        assignments = assignments.filter(
            Q(scope_type=rbac.GrantScope.GLOBAL)
            | Q(scope_type=rbac.GrantScope.SPACE, scope_id=space_id)
        )
    return assignments.filter(
        role__permissions__codename__in=codenames
    ).values_list('role__permissions__codename', flat=True).distinct()


def has_all(user, codenames, space=None):
    """Whether a user holds every named permission in one database query."""
    required = frozenset(codenames)
    if not required:
        return True
    if not _is_authenticated_user(user):
        return False
    return required.issubset(_permission_query(user, required, space))


def has_any(user, codenames, space=None):
    """Whether a user holds at least one named permission in one query."""
    choices = tuple(dict.fromkeys(codenames))
    if not choices or not _is_authenticated_user(user):
        return False
    return _permission_query(user, choices, space).exists()


def has_role(user, name, space=None):
    """Whether ``user`` holds the role ``name`` at the given scope (plan §1.4).

    The sibling of :func:`has` for a guard that names a role rather than a
    permission (see ``core.workflows``): a role is held if any assignment of it
    to the user, directly or through a group, has a scope reaching ``space``.
    """
    if not _is_authenticated_user(user):
        return False
    space_id = _space_id(space)
    return any(
        row['role__name'] == name
        for row in _applicable_assignments(user, space_id)
    )


class _UserPolicy:
    """A :class:`core.workflows.Policy` backed by the RBAC rows for one actor."""

    __slots__ = ('_user', '_space')

    def __init__(self, user, space):
        self._user = user
        self._space = space

    def can(self, permission):
        return has(self._user, permission, self._space)

    def has_role(self, role):
        return has_role(self._user, role, self._space)


def policy_for(user, space=None):
    """The :class:`core.workflows.Policy` an actor moves entities as.

    Pass the result to ``transition(..., policy=policy_for(user, space))`` and a
    transition's ``permission``/``role`` guard is judged against the user's real
    grants. A guard names ``topic.publish`` or ``moderator`` as data; this adapts
    that question to :func:`has` / :func:`has_role` for the actor and space.
    """
    return _UserPolicy(user, space)


# ---------------------------------------------------------------------------
# Notification templates (Phase 11)
# ---------------------------------------------------------------------------


class NotificationNotConfigured(LookupError):
    """No active ``NotificationTemplate`` row exists for the key."""


def _load_template_row(key, locale="en"):
    """The cached ``NotificationTemplate`` row as a plain dict, or ``None``.

    The row is cached, not a rendered message, for the same reason settings and
    flags cache the row: invalidation is exact. ``NotificationTemplate.save``
    clears precisely this key, so an edited template renders the new wording on
    the next call with no deploy and no cache flush.
    """
    cache_key = notifications.template_cache_key(key, locale)
    cached = cache.get(cache_key)
    if cached == _CACHE_MISS:
        return None
    if cached is not None:
        return cached

    row = (
        NotificationTemplate.objects.filter(key=key, locale=locale)
        .values('channel', 'subject', 'body', 'variables', 'is_active')
        .first()
    )
    cache.set(cache_key, row if row is not None else _CACHE_MISS, _CACHE_TIMEOUT)
    return row


def notification_template(key, locale=None):
    """The active template row for ``key`` as a dict, or ``None``.

    The read path treats an inactive template as unconfigured, the way
    ``feature_enabled`` treats a flag with its master switch off as off: a
    template seeded for a later release is not resolvable until its phase turns
    it on. Returns ``None`` when no row exists or the row is inactive.
    """
    from django.utils.translation import get_language

    language = (locale or get_language() or "en").split("-")[0]
    candidates = [language]
    if language != "en":
        candidates.append("en")
    for candidate in candidates:
        row = _load_template_row(key, candidate)
        if row and row["is_active"]:
            return row
    return None


def render_notification(key, context=None, *, locale=None):
    """Render the active template ``key`` against ``context`` (plan §1.4).

    The one read path for message wording, the counterpart to ``settings.get``
    and ``feature_enabled``. It resolves the active row (cached) and substitutes
    every ``{{ name }}`` placeholder from ``context``, returning a
    ``core.notifications.RenderedNotification(channel, subject, body)``.

    Raises :class:`NotificationNotConfigured` when no active row exists, and
    ``core.notifications.TemplateRenderError`` when a placeholder has no value in
    ``context`` -- a missing value is a fault the caller must see, not a message
    that ships with a literal placeholder in it.
    """
    row = notification_template(key, locale=locale)
    if row is None:
        raise NotificationNotConfigured(
            f'no active notification template for key {key!r}'
        )
    return notifications.render(
        channel=row['channel'],
        subject=row['subject'],
        body=row['body'],
        context=context or {},
    )


# ---------------------------------------------------------------------------
# Markdown rendering (Phase 13)
# ---------------------------------------------------------------------------

# The Setting that selects the Markdown flavor. Named here so the read path and
# the seed migration cannot disagree about the key.
MARKDOWN_FLAVOR_KEY = 'editor.markdown_flavor'


def markdown_flavor():
    """The configured Markdown flavor, or the default when none is set.

    Reads the ``editor.markdown_flavor`` ``Setting`` through the same accessor as
    every other value. An unset row yields the built-in default; a value that is
    not a known flavor is a misconfiguration, so it is audited and the default is
    used -- a render path must not 500 the page a user is reading over a bad
    flavor name.
    """
    configured = settings.get(
        MARKDOWN_FLAVOR_KEY, default=rendering.DEFAULT_FLAVOR.value
    )
    try:
        return rendering.validate_flavor(configured)
    except ValueError as exc:
        audit_emit(
            'setting.read.invalid',
            key=MARKDOWN_FLAVOR_KEY,
            scope=str(ScopeType.GLOBAL),
            error=str(exc),
        )
        return rendering.DEFAULT_FLAVOR.value


def render_markdown(text, flavor=None, *, link_resolver=None):
    """Render Markdown ``text`` to sanitized HTML (plan §1.4, Phase 13).

    The read-path entry point for turning a Markdown body into display HTML, the
    counterpart to ``render_notification``. With no ``flavor`` it uses the
    ``editor.markdown_flavor`` ``Setting`` (see :func:`markdown_flavor`), so an
    operator selects the pipeline with no deploy. A caller may pass an explicit
    ``MarkdownFlavor`` or its value to override the Setting -- the data migration
    that backfills ``body_html`` does exactly this.

    The parsing and sanitizing happen in the pure ``core.rendering.render``; this
    function only resolves the configuration.
    """
    text = '' if text is None else str(text)
    text_limit = max_editor_chars()
    if len(text) > text_limit:
        raise rendering.RenderInputTooLarge(
            f'Markdown is too long. The maximum is {text_limit:,} characters.'
        )
    resolved = flavor if flavor is not None else markdown_flavor()
    return rendering.render(text, resolved, link_resolver=link_resolver)


def max_editor_chars():
    """Configured editor limit, never above the renderer's hard ceiling."""
    value = settings.get('editor.max_chars', default=200_000)
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = 200_000
    return min(max(value, 1), rendering.MAX_RENDER_CHARS)


def editor_autosave_seconds():
    """Configured local draft debounce, clamped to a practical interval."""
    value = settings.get('editor.autosave_seconds', default=5)
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = 5
    return min(max(value, 1), 60)


# ---------------------------------------------------------------------------
# Media attachment policy (Phase 16)
# ---------------------------------------------------------------------------

# The Settings that bound an entry attachment. Named here so the read path, the
# upload view, and the seed migrations cannot disagree about a key.
MEDIA_ALLOWED_TYPES_KEY = 'media.allowed_types'
MEDIA_MAX_UPLOAD_MB_KEY = 'media.max_upload_mb'


def allowed_media_types():
    """The configured content-type allow-list, or the default when unset (Phase 16).

    Reads the ``media.allowed_types`` ``Setting`` through the same accessor as
    every other value and returns a frozenset of bare content types (see
    ``core.media.normalized_allowed``). An unset row yields the built-in default;
    a malformed value is a misconfiguration, so it is audited and the default is
    used -- the upload path must not 500 a user's request over an operator typo,
    and the default is the curated safe list, not "allow everything".
    """
    configured = settings.get(MEDIA_ALLOWED_TYPES_KEY, default=None)
    if configured is None:
        return media.DEFAULT_ALLOWED_TYPES
    try:
        return media.normalized_allowed(configured)
    except ValueError as exc:
        audit_emit(
            'setting.read.invalid',
            key=MEDIA_ALLOWED_TYPES_KEY,
            scope=str(ScopeType.GLOBAL),
            error=str(exc),
        )
        return media.DEFAULT_ALLOWED_TYPES


def max_upload_bytes():
    """The configured upload ceiling in bytes, or the default when unset (Phase 16).

    Reads the ``media.max_upload_mb`` ``Setting`` (seeded by Phase 7a). A value
    that is not a whole number of megabytes is a misconfiguration: it is audited
    and the built-in default applies, matching ``allowed_media_types``.
    """
    configured = settings.get(
        MEDIA_MAX_UPLOAD_MB_KEY, default=media.DEFAULT_MAX_UPLOAD_MB
    )
    try:
        return media.max_bytes(configured)
    except (TypeError, ValueError) as exc:
        audit_emit(
            'setting.read.invalid',
            key=MEDIA_MAX_UPLOAD_MB_KEY,
            scope=str(ScopeType.GLOBAL),
            error=str(exc),
        )
        return media.max_bytes(media.DEFAULT_MAX_UPLOAD_MB)


def max_attachments_per_entry():
    """Resolve the per-entry attachment ceiling, failing safely to 20."""
    value = settings.get('media.max_per_entry', default=20)
    try:
        return min(max(int(value), 0), 1000)
    except (TypeError, ValueError):
        audit_emit('setting.read.invalid', key='media.max_per_entry',
                   scope=str(ScopeType.GLOBAL), error='expected an integer from 0 to 1000')
        return 20
