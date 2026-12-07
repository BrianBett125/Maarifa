"""Phase 3 checks for the Celery worker and its Redis broker wiring.

Phase 11 moved product cadence out of ``settings`` and into ``ScheduleConfig``
rows: the static ``CELERY_BEAT_SCHEDULE`` base stays empty and
``ll_project.celery`` fills beat's schedule from ``core.beat.load_beat_schedule``
when the app is configured. The two tests at the bottom pin that split.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.conf import settings
from django.test import override_settings

from ll_project.celery import app
from ll_project.tasks import heartbeat

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_heartbeat_runs_eagerly_in_tests():
    """A task can execute deterministically without starting a worker."""
    with override_settings(CELERY_TASK_ALWAYS_EAGER=True):
        result = heartbeat.delay()

    assert result.get() == 'ok'


def test_heartbeat_is_registered_for_a_standalone_worker():
    """The worker imports project-level tasks as well as app-owned tasks."""
    assert heartbeat.name in app.tasks


def test_celery_uses_the_configured_redis_broker():
    """A broker connection can be opened against the configured Redis service."""
    assert app.conf.broker_url == settings.CELERY_BROKER_URL

    with app.connection_for_write() as connection:
        connection.ensure_connection(max_retries=1)
        assert connection.connected


def test_beat_schedule_base_is_empty_so_cadence_is_data():
    """Product cadence is ScheduleConfig rows (Phase 11), never a settings literal."""
    assert settings.CELERY_BEAT_SCHEDULE == {}


@pytest.mark.django_db
def test_beat_schedule_loader_replaces_the_schedule_from_rows():
    """The ``on_after_configure`` hook fills beat's schedule from the rows.

    Calling the hook with an enabled ``ScheduleConfig`` row replaces whatever
    beat's schedule held with the loader's result, which is what proves the wiring
    in ``ll_project.celery`` runs the loader rather than reading a static value.
    """
    from core.models import ScheduleConfig
    from ll_project.celery import _load_beat_schedule

    ScheduleConfig.objects.create(
        name='test.beat.wiring',
        task='ll_project.tasks.heartbeat',
        minute='*/5',
        enabled=True,
    )
    app.conf.beat_schedule = {'stale.entry': {'task': 'gone'}}

    _load_beat_schedule(sender=app)

    assert 'stale.entry' not in app.conf.beat_schedule
    assert app.conf.beat_schedule['test.beat.wiring']['task'] == (
        'll_project.tasks.heartbeat'
    )


def test_procfile_declares_worker_and_beat_processes():
    procfile = (PROJECT_ROOT / 'Procfile').read_text(encoding='utf-8')

    assert re.search(r'^worker: celery -A ll_project worker\b', procfile, re.MULTILINE)
    assert re.search(r'^beat: celery -A ll_project beat\b', procfile, re.MULTILINE)
