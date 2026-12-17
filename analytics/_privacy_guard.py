"""Private capability used only by the analytics privacy service."""

from contextlib import contextmanager
from contextvars import ContextVar

_privacy_mutation = ContextVar('analytics_privacy_mutation', default=False)


def privacy_mutation_allowed():
    return _privacy_mutation.get()


@contextmanager
def _allow_privacy_mutation():
    token = _privacy_mutation.set(True)
    try:
        yield
    finally:
        _privacy_mutation.reset(token)
