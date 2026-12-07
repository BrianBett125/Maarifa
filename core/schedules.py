"""Pure crontab-field logic for ``ScheduleConfig`` (plan §1.4, Phase 11).

Job cadence is data: a scheduled task's timing lives in a ``ScheduleConfig``
row, not a cron in a file. This module holds the part of that contract that is
deterministic and free of ORM access, so the storage contract
(``core.models.ScheduleConfig``) and the Celery-beat loader (``core.beat``)
share one definition of a valid crontab -- the same split the other ``core``
concerns use.

What lives here:

* ``CRON_FIELDS`` -- the five standard fields, in canonical order.
* ``CRON_RANGES`` -- the valid numeric range of each field.
* ``validate_crontab`` -- the write-time gate (``ScheduleConfig.clean``): a
  field outside its range, or with a malformed step/range, is a write error
  rather than a scheduler that raises only when beat starts.
* ``cron_expression`` -- the five fields as the ``m h dom mon dow`` string an
  operator reads and a preview shows.

The accepted grammar per field is the conventional one: ``*``, a number, a
range ``a-b``, a step ``*/n`` or ``a-b/n``, and comma-separated lists of those.
Names (``mon``, ``jan``) are not accepted; the seed and the fields are numeric,
which keeps the validator and Celery's own parser in agreement.
"""

# The five fields, in the order Celery's ``crontab`` and the standard crontab
# expression use them.
CRON_FIELDS = ('minute', 'hour', 'day_of_month', 'month_of_year', 'day_of_week')

# The valid inclusive numeric range of each field. ``day_of_week`` admits 0-7
# because both ``0`` and ``7`` denote Sunday in common cron dialects.
CRON_RANGES = {
    'minute': (0, 59),
    'hour': (0, 23),
    'day_of_month': (1, 31),
    'month_of_year': (1, 12),
    'day_of_week': (0, 7),
}


def _validate_number(text, field, low, high):
    if not text.isdigit():
        raise ValueError(f'{field} value must be a number, got {text!r}')
    value = int(text)
    if not low <= value <= high:
        raise ValueError(f'{field} value {value} is outside {low}-{high}')


def _validate_part(part, field, low, high):
    """Validate one comma-separated element: ``*``, ``n``, ``a-b``, with a step."""
    if part == '*':
        return
    base, sep, step = part.partition('/')
    if sep:
        if not step.isdigit() or int(step) < 1:
            raise ValueError(f'{field} step must be a positive integer, got {step!r}')
    if base == '*':
        return
    if '-' in base:
        start, _, end = base.partition('-')
        _validate_number(start, field, low, high)
        _validate_number(end, field, low, high)
        if int(start) > int(end):
            raise ValueError(f'{field} range {base!r} is descending')
    else:
        _validate_number(base, field, low, high)


def _validate_field(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be a non-empty crontab field')
    low, high = CRON_RANGES[field]
    for part in value.split(','):
        _validate_part(part.strip(), field, low, high)


def validate_crontab(fields):
    """Raise ``ValueError`` unless ``fields`` is a valid five-field crontab.

    ``fields`` is a mapping of the five :data:`CRON_FIELDS` to their strings.
    Every field must be present and name no field outside the set, so a typo
    such as ``day_of_week`` spelled ``weekday`` is a write error rather than a
    silently ignored schedule. This is the single definition of a valid cadence:
    ``ScheduleConfig.clean`` calls it at write time.
    """
    if not isinstance(fields, dict):
        raise ValueError('crontab fields must be a mapping')
    unknown = set(fields) - set(CRON_FIELDS)
    if unknown:
        raise ValueError(f'unknown crontab fields: {", ".join(sorted(unknown))}')
    missing = [name for name in CRON_FIELDS if name not in fields]
    if missing:
        raise ValueError(f'missing crontab fields: {", ".join(missing)}')
    for name in CRON_FIELDS:
        _validate_field(fields[name], name)


def cron_expression(fields):
    """The five fields as the ``m h dom mon dow`` string a human reads."""
    return ' '.join(str(fields[name]) for name in CRON_FIELDS)


__all__ = [
    'CRON_FIELDS',
    'CRON_RANGES',
    'cron_expression',
    'validate_crontab',
]
