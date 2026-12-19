"""Audit sink for configuration, admin, and auth operations (plan §1.4, Phase 12).

Every configuration write and every rejected read emits through here, and so do
login/logout. Phase 12 backs the sink with the append-only ``AuditRecord`` model:
with no override registered, ``emit`` persists one immutable row. A test can
register its own hook with ``set_audit_hook`` to capture events in memory
instead, which is how the earlier phases' suites assert the event shape without
touching the audit table.

The module lives on its own -- separate from the models and the read path -- so
``Setting.save`` and ``core.config`` can both reach the sink without importing
one another, and so the persistence step is a lazy import rather than a
module-level cycle.

Two request-scoped values travel with each event: the request id and the acting
user. They are carried in ``contextvars`` so a model ``save`` -- which has no
``request`` parameter -- still records who did it and under which request id.
``RequestIDMiddleware`` (``core.middleware``) binds them for the life of a
request; outside a request both are empty.

Callers must never pass a decrypted secret in ``fields``; the models redact
before they emit, and a gate test asserts a secret plaintext never reaches the
sink.
"""

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

logger = logging.getLogger('core.audit')

# An explicit override used by tests. ``None`` means "persist": the Phase 12
# sink is the audit table itself, not the log.
_hook = None

_request_id: ContextVar[str] = ContextVar('audit_request_id', default='')
_request: ContextVar[object] = ContextVar('audit_request', default=None)
_privacy_anonymization: ContextVar[bool] = ContextVar(
    'audit_privacy_anonymization', default=False
)

# A target is named by the first of these fields the event carries, so
# ``setting.write`` records the key and ``role.delete`` the name, with no
# per-model wiring.
_TARGET_FIELDS = ('key', 'name', 'codename')


def set_audit_hook(hook):
    """Register a sink that receives each audited operation.

    ``hook`` is called as ``hook(action, fields)``. ``fields`` is a plain dict
    and never contains a decrypted secret. Pass ``None`` to restore the default
    sink -- which persists an ``AuditRecord`` row -- so a test that captured
    events in memory puts the real sink back when it finishes.
    """
    global _hook
    _hook = hook


def emit(action, **fields):
    """Record one audited operation.

    The registered hook wins when there is one (a test capturing events, or a
    later phase that needs a different sink); otherwise the event is persisted
    as one ``AuditRecord`` row.
    """
    if _hook is not None:
        _hook(action, fields)
        return
    record_event(action, fields)


# --- Request scope ----------------------------------------------------------


def new_request_id():
    """A fresh request id, used when a request carries none of its own."""
    return uuid4().hex


def bind_request(request_id, request=None):
    """Bind the current request id and request to this context.

    Returns tokens to hand back to ``unbind_request``; the middleware holds them
    for the life of the request so the values do not leak into the next request
    that reuses the worker's context.
    """
    return _request_id.set(request_id or ''), _request.set(request)


def unbind_request(tokens):
    """Undo ``bind_request``, restoring the values bound before it."""
    request_id_token, request_token = tokens
    _request.reset(request_token)
    _request_id.reset(request_id_token)


def current_request_id():
    """The request id bound to this context, or ``''`` outside a request."""
    return _request_id.get()


def current_actor():
    """The authenticated user bound to this context, or ``None``.

    The request is resolved lazily -- ``request.user`` is only read when an
    event is actually recorded -- so binding a request never triggers an
    authentication lookup on its own.
    """
    request = _request.get()
    if request is None:
        return None
    user = getattr(request, 'user', None)
    if user is not None and getattr(user, 'is_authenticated', False):
        return user
    return None


# --- Persistence ------------------------------------------------------------


def record(actor=None, action='', target='', before=None, after=None, request_id=None):
    """Persist one immutable audit row and return it.

    ``actor`` and ``request_id`` default to the values bound to the current
    request, so a caller inside a request names neither. ``before``/``after``
    are JSON-serialisable snapshots; a secret's plaintext must never appear in
    either.
    """
    from .models import AuditRecord  # lazy import: models imports this module

    if actor is None:
        actor = current_actor()
    if request_id is None:
        request_id = current_request_id()
    return AuditRecord.objects.create(
        actor=actor,
        action=action,
        target=target,
        before=before,
        after=after,
        request_id=request_id or '',
    )


def record_event(action, fields):
    """Adapt a model's ``emit(action, **fields)`` call into one audit row.

    A write stores its fields as ``after`` and a delete as ``before``, so an
    event is legible without a schema per model. The target is the first of the
    event's naming fields.
    """
    data = {key: _json_safe(value) for key, value in fields.items()}
    target = _target_of(data)
    if action.endswith('.delete'):
        before, after = data, None
    else:
        before, after = None, data
    return record(action=action, target=target, before=before, after=after)


@contextmanager
def _allow_privacy_anonymization():
    """Allow only the privacy service to scrub identifiers in audit rows."""
    token = _privacy_anonymization.set(True)
    try:
        yield
    finally:
        _privacy_anonymization.reset(token)


def privacy_anonymization_allowed():
    return _privacy_anonymization.get()


def anonymize_user_records(user):
    """Strip personal fields while retaining audit action and timestamp."""
    from .models import AuditRecord

    records = AuditRecord.objects.filter(actor_id=user.pk)
    count = records.count()
    if count:
        with _allow_privacy_anonymization():
            records.update(
                actor=None, target='', before=None, after=None, request_id=''
            )
    return count


def _target_of(data):
    for field in _TARGET_FIELDS:
        value = data.get(field)
        if value:
            return str(value)
    return ''


def _json_safe(value):
    """Coerce a field value into something ``JSONField`` can store.

    The models emit primitives today; this guards a future caller that passes a
    model instance (a ``User``, a ``Role``) from turning the audit write into a
    serialization error that would mask the operation being audited.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return str(value)
