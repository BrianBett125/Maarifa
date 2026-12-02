"""Pure value handling for the configuration engine.

Everything in this module is deterministic and free of ORM access: given the
same ``(value, value_type)`` the result is identical, which is what makes it
cheap to test exhaustively. ``core.models`` uses it for write-time validation
and ``core.config`` uses it for read-time coercion, so the two paths can never
disagree about what a valid value is.

Keeping this separate from ``core.models`` is deliberate: ``core.config`` must
import it without importing a model, or the two modules would form an import
cycle.
"""

import json
import re

from django.core.validators import RegexValidator
from django.db import models

# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class ValueType(models.TextChoices):
    """The declared type of a setting's value (plan §1.4)."""

    STR = 'str', 'String'
    INT = 'int', 'Integer'
    FLOAT = 'float', 'Float'
    BOOL = 'bool', 'Boolean'
    JSON = 'json', 'JSON'
    DURATION = 'duration', 'Duration'
    CRON = 'cron', 'Cron expression'


class ScopeType(models.TextChoices):
    """Where a setting row applies. Precedence is user > space > global."""

    GLOBAL = 'global', 'Global'
    USER = 'user', 'User'
    SPACE = 'space', 'Space'


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------

# A namespaced slug: ``media.max_upload_mb``. Django's built-in SlugField
# rejects the dot, so the key is a CharField with this validator instead. It is
# a ``RegexValidator`` (raising ``ValidationError``) rather than a plain
# function (which would raise ``ValueError``): model field validators run inside
# ``full_clean`` and the admin form, both of which expect ``ValidationError``.
# ``\Z`` not ``$`` so a trailing newline cannot slip a bad key past the check.
KEY_PATTERN = r'^[a-z0-9]+(?:[._-][a-z0-9]+)*\Z'

validate_key = RegexValidator(
    regex=KEY_PATTERN,
    message=(
        "key must be a namespaced slug of lower-case letters, digits and "
        "'.', '_' or '-' separators (for example 'search.page_size')"
    ),
)


# ---------------------------------------------------------------------------
# Cache keys
# ---------------------------------------------------------------------------


def setting_cache_key(key, scope_type, scope_id):
    """The Redis key for one setting *row* (never a composed resolution).

    Caching the row, not the resolved value, is what keeps invalidation exact:
    writing a global row clears exactly the global cache entry, and every
    resolution that could consult it re-reads it on the next call.
    """
    scope = f'{scope_type}:{scope_id}' if scope_id is not None else str(scope_type)
    return f'core.config.setting:{scope}:{key}'


# ---------------------------------------------------------------------------
# Coercion and validation
# ---------------------------------------------------------------------------

_TRUE_STRINGS = {'true', '1', 'yes', 'on', 't', 'y'}
_FALSE_STRINGS = {'false', '0', 'no', 'off', 'f', 'n'}
_INT_RE = re.compile(r'^[+-]?\d+$')

# 'ms' must precede 'm' in the alternation: regex alternation is ordered, so
# the longer unit has to win or '500ms' would parse as 500 minutes.
_DURATION_RE = re.compile(r'^(\d+(?:\.\d+)?)\s*(ms|s|m|h|d|w)$')
_DURATION_UNIT_SECONDS = {
    'ms': 0.001,
    's': 1,
    'm': 60,
    'h': 3600,
    'd': 86400,
    'w': 604800,
}

_CRON_FIELD_RE = re.compile(r'^[\d*/,\-]+$')
_CRON_FIELDS = 5


def _normalize_seconds(seconds):
    """Return an ``int`` when the value is whole, otherwise a ``float``."""
    return int(seconds) if float(seconds).is_integer() else float(seconds)


def _normalize_str(value):
    if not isinstance(value, str):
        raise ValueError(f'expected a string, got {type(value).__name__}')
    return value


def _normalize_int(value):
    if isinstance(value, bool):
        raise ValueError('expected an integer, got a boolean')
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and _INT_RE.match(value.strip()):
        return int(value.strip())
    raise ValueError(f'expected an integer, got {value!r}')


def _normalize_float(value):
    if isinstance(value, bool):
        raise ValueError('expected a number, got a boolean')
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError as exc:
            raise ValueError(f'expected a number, got {value!r}') from exc
    raise ValueError(f'expected a number, got {value!r}')


def _normalize_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        token = value.strip().lower()
        if token in _TRUE_STRINGS:
            return True
        if token in _FALSE_STRINGS:
            return False
    raise ValueError(f'expected a boolean, got {value!r}')


def _normalize_json(value):
    try:
        json.dumps(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'value is not JSON-serialisable: {exc}') from exc
    return value


def _normalize_duration(value):
    if isinstance(value, bool):
        raise ValueError('expected a duration, got a boolean')
    if isinstance(value, (int, float)):
        return _normalize_seconds(value)
    if isinstance(value, str):
        match = _DURATION_RE.match(value.strip())
        if match:
            amount, unit = match.groups()
            return _normalize_seconds(float(amount) * _DURATION_UNIT_SECONDS[unit])
    raise ValueError(
        f'expected a duration in seconds or "<n><unit>" with a unit of '
        f"ms/s/m/h/d/w, got {value!r}"
    )


def _normalize_cron(value):
    if not isinstance(value, str):
        raise ValueError(f'expected a cron string, got {type(value).__name__}')
    fields = value.split()
    if len(fields) != _CRON_FIELDS or not all(
        _CRON_FIELD_RE.match(field) for field in fields
    ):
        raise ValueError(
            f'expected a {_CRON_FIELDS}-field cron expression, got {value!r}'
        )
    return ' '.join(fields)


_NORMALIZERS = {
    ValueType.STR: _normalize_str,
    ValueType.INT: _normalize_int,
    ValueType.FLOAT: _normalize_float,
    ValueType.BOOL: _normalize_bool,
    ValueType.JSON: _normalize_json,
    ValueType.DURATION: _normalize_duration,
    ValueType.CRON: _normalize_cron,
}


def normalize(value, value_type):
    """Return the canonical Python value for ``value_type``.

    Raises ``ValueError`` with a human-readable message when ``value`` cannot be
    used as ``value_type``. This is the single definition of "valid value" that
    both the admin (write time) and the accessor (read time) go through.
    """
    try:
        normalizer = _NORMALIZERS[value_type]
    except KeyError as exc:
        valid = ', '.join(_NORMALIZERS)
        raise ValueError(f'unknown value_type {value_type!r}; expected one of {valid}') from exc
    return normalizer(value)


def parse_text(text, value_type):
    """Turn an admin text field into a typed value, then normalise it.

    The admin edits every setting as text; this is where that text becomes the
    Python value that gets stored, so a typo like ``"abc"`` for an ``int``
    fails here rather than silently landing a bad row in the database.
    """
    if not isinstance(text, str):
        raise ValueError('value must be entered as text')
    stripped = text.strip()
    if value_type == ValueType.STR:
        return normalize(text, value_type)
    if value_type == ValueType.JSON:
        try:
            decoded = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f'invalid JSON: {exc.msg}') from exc
        return normalize(decoded, value_type)
    return normalize(stripped, value_type)
