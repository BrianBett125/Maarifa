"""Load Celery-beat entries from ``ScheduleConfig`` rows (plan §1.4, Phase 11).

Job cadence is data: beat's schedule is built from the enabled ``ScheduleConfig``
rows rather than hardcoded in ``settings``. ``ll_project.celery`` calls
:func:`load_beat_schedule` from its ``on_after_configure`` hook, so the rows are
read when the app is configured -- at beat startup -- and again on the next
reload (restarting the beat process). There is no live push into a running beat:
the admin runs in the web process, so the honest contract is "read at startup,
picked up on reload", which is exactly what the phase asks for.

The loader is defensive by design. Beat must never fail to start because the
table is missing (a migration in progress) or the database is unreachable: on any
read fault it logs and returns an empty schedule, so beat starts with nothing
scheduled rather than crashing. A single malformed row is skipped with a warning
rather than taking the whole schedule down; the write-time gate
(``core.schedules.validate_crontab``) is what keeps such a row out of the table,
and this is the read-side backstop for a row that skipped that gate.
"""

import logging

from celery.schedules import crontab

from .models import ScheduleConfig

logger = logging.getLogger('core.beat')


def _entry_for(row):
    """One beat entry: the task path and a :class:`celery.schedules.crontab`.

    ``crontab`` validates its arguments, so a stored field that skipped
    ``ScheduleConfig.clean`` raises here and the caller skips the row.
    """
    return {'task': row.task, 'schedule': crontab(**row.crontab_fields())}


def load_beat_schedule():
    """The Celery ``beat_schedule`` mapping built from enabled rows.

    Returns ``{}`` when there are no enabled rows, when the table does not exist
    yet, or when the database cannot be reached -- beat still starts. Each row's
    beat-entry key is its ``name``; a row whose stored fields cannot build a
    ``crontab`` is skipped and logged.
    """
    try:
        rows = list(ScheduleConfig.objects.filter(enabled=True))
    except Exception as exc:  # noqa: BLE001 - beat must start whatever the DB does
        logger.warning(
            'core.beat: could not read ScheduleConfig rows (%s); '
            'beat starts with no scheduled entries',
            exc,
        )
        return {}

    schedule = {}
    for row in rows:
        try:
            schedule[row.name] = _entry_for(row)
        except Exception as exc:  # noqa: BLE001 - one bad row must not kill beat
            logger.warning(
                'core.beat: skipping ScheduleConfig %r: %s', row.name, exc
            )
    return schedule


__all__ = ['load_beat_schedule']
