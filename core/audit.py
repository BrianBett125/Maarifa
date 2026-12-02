"""Audit sink for configuration operations.

Every configuration write and every rejected read emits through here. Phase 12
backs the sink with the append-only ``AuditRecord`` model; until then the
default sink is a debug log. It lives on its own so the write path
(``Setting.save``) and the read path (``core.config``) can both reach it without
importing one another, and so the eventual ``AuditRecord`` wiring is a one-line
registration instead of an edit to every caller.

Callers must never pass a decrypted secret in ``fields``; the engine redacts
before it emits. A gate test asserts a secret plaintext never reaches the sink.
"""

import logging

logger = logging.getLogger('core.audit')

_hook = None


def set_audit_hook(hook):
    """Register the sink that receives each audited operation.

    ``hook`` is called as ``hook(action, fields)``. ``fields`` is a plain dict
    and never contains a decrypted secret. Pass ``None`` to restore the default
    debug-log sink -- which is what a test does to keep itself isolated.
    """
    global _hook
    _hook = hook


def emit(action, **fields):
    """Record one audited operation.

    The registered hook (Phase 12's ``AuditRecord`` writer) is preferred; with
    none registered the event is only logged, at DEBUG, so the config engine can
    be imported and exercised before the audit table exists.
    """
    if _hook is not None:
        _hook(action, fields)
    else:
        logger.debug('config audit %s: %s', action, fields)
