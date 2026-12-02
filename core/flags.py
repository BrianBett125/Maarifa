"""Pure feature-flag logic (plan §1.4, Phase 8).

Everything here is deterministic and free of ORM access, so it is cheap to test
exhaustively and the write path and the read path cannot disagree:

* ``validate_rollout`` is the write-time gate (``FeatureFlag.clean``) -- a bad
  rollout is rejected before it lands in the database.
* ``evaluate`` is the read-time decision, given a stored rollout and a subject.
* ``rollout_bucket`` is the deterministic per-user bucketing a percentage
  rollout is built on.

Keeping this out of ``core.models`` lets ``core.config`` import the evaluation
without importing a model, the same split ``core.values`` provides for settings.
"""

import hashlib

from django.utils import timezone
from django.utils.dateparse import parse_datetime

# The only keys a rollout object may carry (plan §1.4). A typo or a leftover key
# is a write error rather than a silently ignored rule.
ROLLOUT_FIELDS = frozenset(
    {'percentage', 'roles', 'users', 'spaces', 'not_before', 'not_after'}
)

# The number of buckets a percentage is measured against. A bucket is an int in
# ``[0, _BUCKET_COUNT)``; a percentage ``P`` includes buckets ``0..P-1``.
_BUCKET_COUNT = 100


# ---------------------------------------------------------------------------
# Cache key
# ---------------------------------------------------------------------------


def flag_cache_key(key):
    """The Redis key for one flag row.

    Caching the *row*, not the resolved boolean, keeps invalidation exact: a
    write clears precisely this key and the next read re-decides against the
    current time window.
    """
    return f'core.config.flag:{key}'


# ---------------------------------------------------------------------------
# Deterministic bucketing
# ---------------------------------------------------------------------------


def rollout_bucket(key, user_id):
    """A stable bucket in ``[0, 100)`` for a ``(flag, user)`` pair.

    SHA-256, deliberately not Python's built-in ``hash()``: ``hash()`` is salted
    per process, so a percentage rollout would flip on every worker restart and
    differ between processes. A digest is stable across processes, deploys, and
    machines, which is what makes the rollout "deterministic per user".

    The flag key is part of the input so the same user can fall into different
    buckets for different flags instead of being all-in or all-out together.
    """
    digest = hashlib.sha256(f'{key}:{user_id}'.encode('utf-8')).digest()
    return int.from_bytes(digest[:8], 'big') % _BUCKET_COUNT


# ---------------------------------------------------------------------------
# Validation (write time)
# ---------------------------------------------------------------------------


def _validate_percentage(value):
    # ``bool`` is an ``int`` in Python; reject it explicitly so ``true`` is not a
    # silent 1%.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('percentage must be a number between 0 and 100')
    if not 0 <= value <= 100:
        raise ValueError('percentage must be between 0 and 100')


def _validate_id_list(value, field):
    if not isinstance(value, list) or not all(
        isinstance(item, int) and not isinstance(item, bool) for item in value
    ):
        raise ValueError(f'{field} must be a list of integer ids')


def _validate_roles(value):
    if not isinstance(value, list) or not all(
        isinstance(role, str) and role.strip() for role in value
    ):
        raise ValueError('roles must be a list of non-empty role names')


def _parse_bound(value, field):
    """Parse one ISO-8601 window bound, raising ``ValueError`` on anything else."""
    if not isinstance(value, str):
        raise ValueError(f'{field} must be an ISO-8601 datetime string')
    try:
        parsed = parse_datetime(value)
    except ValueError as exc:
        raise ValueError(f'{field} is not a valid ISO-8601 datetime') from exc
    if parsed is None:
        raise ValueError(f'{field} is not a valid ISO-8601 datetime')
    if timezone.is_naive(parsed):
        # A window without an offset is ambiguous; comparing it to an aware
        # ``now()`` would raise at read time, so reject it at write time.
        raise ValueError(f'{field} must include a timezone offset (for example ...Z)')
    return parsed


def validate_rollout(rollout):
    """Raise ``ValueError`` unless ``rollout`` is a valid rollout object.

    ``{}`` is valid and means "on for everyone once enabled". ``None`` is not: the
    stored column is a non-null JSON object, so a programmatic writer must pass
    ``{}`` rather than ``None``. This is the single definition of a valid rollout:
    ``FeatureFlag.clean`` calls it at write time, and the admin and any
    programmatic writer share the gate.
    """
    if not isinstance(rollout, dict):
        raise ValueError('rollout must be a JSON object')

    unknown = set(rollout) - ROLLOUT_FIELDS
    if unknown:
        raise ValueError(f'unknown rollout fields: {", ".join(sorted(unknown))}')

    if rollout.get('percentage') is not None:
        _validate_percentage(rollout['percentage'])
    for field in ('users', 'spaces'):
        if rollout.get(field) is not None:
            _validate_id_list(rollout[field], field)
    if rollout.get('roles') is not None:
        _validate_roles(rollout['roles'])

    not_before = not_after = None
    if rollout.get('not_before') is not None:
        not_before = _parse_bound(rollout['not_before'], 'not_before')
    if rollout.get('not_after') is not None:
        not_after = _parse_bound(rollout['not_after'], 'not_after')
    if not_before is not None and not_after is not None and not_before > not_after:
        raise ValueError('not_before must not be after not_after')


# ---------------------------------------------------------------------------
# Evaluation (read time)
# ---------------------------------------------------------------------------


# A stored targeting field that is present but cannot be read (a bad percentage,
# a non-list allow-list). Distinct from "absent" so the read path can fail closed
# on unreadable targeting while still reading a valid-but-empty list as "no
# targets".
_UNREADABLE = object()


def _parse_bound_or_none(value):
    """A stored bound as a datetime, or ``None`` if it is missing/unusable.

    The read path never raises on a malformed stored value: a hand-edited row
    degrades to "no window" rather than breaking every request that reads it. A
    naive bound counts as unusable -- the write gate rejects it, and comparing it
    to an aware ``now()`` would raise.
    """
    if not value:
        return None
    try:
        parsed = parse_datetime(value)
    except (ValueError, TypeError):
        return None
    if parsed is not None and timezone.is_naive(parsed):
        return None
    return parsed


def _percentage_or_none(value):
    """A stored percentage: a number in ``[0, 100]``, ``None`` if absent, or
    ``_UNREADABLE`` if present but unusable.

    Complements ``_parse_bound_or_none`` so a hand-edited row cannot crash a
    read. An out-of-range or non-numeric value is *unreadable*, not absent: the
    rollout declared a percentage we cannot honour, so the caller fails closed
    instead of falling open to everyone.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _UNREADABLE
    if not 0 <= value <= 100:
        return _UNREADABLE
    return value


def _list_or_none(value):
    """A stored targeting list, ``None`` if absent, or ``_UNREADABLE`` if the
    wrong shape.

    A present list -- including an empty one -- is returned as-is, so a valid
    empty allow-list reads as "no targets" rather than "unreadable".
    """
    if value is None:
        return None
    if not isinstance(value, list):
        return _UNREADABLE
    return value


def evaluate(rollout, *, key, user_id=None, space_id=None, roles=(), now=None):
    """Whether a subject is inside ``rollout`` (the flag is already enabled).

    Decision order:

    1. **Time window** -- ``not_before``/``not_after`` exclude everyone outside
       it, whatever else the rollout says.
    2. **Explicit allow** -- the user id in ``users``, or the space id in
       ``spaces``, or a role in ``roles`` forces the flag on. This is how a
       tester or a single tenant is targeted regardless of the percentage.
    3. **Percentage** -- for everyone not explicitly allowed, a per-``(key,
       user)`` bucket decides. A missing user cannot be bucketed, so a partial
       rollout is off for an anonymous subject; ``100`` is on for everyone and
       ``0`` is off for everyone.

    A rollout with no targeting field at all (empty, or only a window) is on for
    everyone once it is inside its window. Role targeting is wired to the RBAC
    engine in Phase 10; until then ``roles`` is always empty and that branch is
    inert, so a roles-only rollout fails closed.

    This is total: a malformed stored value degrades rather than raising, so a
    single bad row cannot turn every request that reads the flag into a 500. It
    is also fail-closed on unreadable targeting: a rollout that names a rule we
    could not read (a bad percentage, a non-list allow-list) turns the flag off
    rather than open, so a corrupt "50% of users" cannot silently become
    "everyone". The one exception is a stored value that is not an object at all
    (``None``, a list): it asserts nothing, so it is read as an empty rollout.
    """
    if not isinstance(rollout, dict):
        # ``None``, a list, a string -- anything that is not the expected object
        # -- degrades to "no rules" rather than crashing ``.get`` below.
        rollout = {}
    now = now or timezone.now()

    not_before = _parse_bound_or_none(rollout.get('not_before'))
    if not_before is not None and now < not_before:
        return False
    not_after = _parse_bound_or_none(rollout.get('not_after'))
    if not_after is not None and now > not_after:
        return False

    users = _list_or_none(rollout.get('users'))
    spaces = _list_or_none(rollout.get('spaces'))
    role_targets = _list_or_none(rollout.get('roles'))
    percentage = _percentage_or_none(rollout.get('percentage'))

    # A field that is present but unreadable means the rollout declares targeting
    # we cannot honour. Fail closed rather than fall open to everyone: a corrupt
    # "50% of users" must never silently become "100%".
    if any(
        value is _UNREADABLE
        for value in (users, spaces, role_targets, percentage)
    ):
        return False

    # Explicit targeting wins over the percentage, so a named user or space is
    # on even when the rollout is a narrow slice. Membership is by ``==``, so an
    # unhashable stray entry cannot raise the way a set intersection would.
    if users and user_id is not None and user_id in users:
        return True
    if spaces and space_id is not None and space_id in spaces:
        return True
    if role_targets and roles and any(role in role_targets for role in roles):
        return True

    if percentage is None:
        # No percentage: on for everyone unless an allow-list named specific
        # subjects (a valid, non-empty list), in which case no match means off.
        targets_someone = bool(users or spaces or role_targets)
        return not targets_someone

    if percentage >= _BUCKET_COUNT:
        return True
    if percentage <= 0:
        return False
    if user_id is None:
        return False
    return rollout_bucket(key, user_id) < percentage


__all__ = [
    'ROLLOUT_FIELDS',
    'evaluate',
    'flag_cache_key',
    'rollout_bucket',
    'validate_rollout',
]
