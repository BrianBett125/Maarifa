"""Celery application configuration for Maarifa's background workers.

The app loads Django settings under the ``CELERY_`` namespace and discovers
tasks from installed Django apps. Product schedules do not live here: they are
resolved from ``ScheduleConfig`` rows by ``core.beat.load_beat_schedule``, which
:func:`_load_beat_schedule` runs when the app is configured (beat startup). A
changed row is picked up on the next reload -- see ``core.beat`` for why there is
no live push into a running beat.
"""

from __future__ import annotations

import os

from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'll_project.settings')

# The namespace ``config_from_object`` reads Django settings under. Held in a
# constant because the beat-schedule override in the hook below must write the
# same prefixed key the configuration view reads: a read of ``beat_schedule``
# resolves ``CELERY_BEAT_SCHEDULE`` first.
NAMESPACE = 'CELERY'

app = Celery('ll_project', include=['ll_project.tasks'])
app.config_from_object('django.conf:settings', namespace=NAMESPACE)
app.autodiscover_tasks()


@app.on_after_configure.connect
def _load_beat_schedule(sender, **kwargs):
    """Populate beat's schedule from ``ScheduleConfig`` rows (plan §1.4, Phase 11).

    Runs when the Celery app is configured, i.e. at beat startup. ``django.setup``
    is called first because the app's models need Django's registry, which is not
    ready while this module is still being imported; it is idempotent, so an
    already-loaded registry is unaffected. The import of ``core.beat`` is deferred
    to here for the same reason.
    """
    import django

    django.setup()
    from core.beat import load_beat_schedule

    # Not ``sender.conf.beat_schedule = ...``. The configuration view resolves a
    # read of ``beat_schedule`` to the prefixed ``CELERY_BEAT_SCHEDULE`` first,
    # and that key is already present in the settings source -- the empty static
    # base in ``ll_project.settings``. Assigning the bare attribute writes
    # ``changes['beat_schedule']``, which the settings source shadows on read, so
    # the loaded rows would never be seen and beat would schedule nothing.
    # Writing the same prefixed key the read resolves puts the rows at the top of
    # the chain, ahead of the static base.
    sender.conf[f'{NAMESPACE}_BEAT_SCHEDULE'] = load_beat_schedule()
