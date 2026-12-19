"""Phase 11 gate tests: beat schedules, from the pure crontab to the beat loader.

Job cadence is data (plan §1.4): beat's schedule is built from the enabled
``ScheduleConfig`` rows, not hardcoded in ``settings``. The properties that matter
are pinned here: the write gate rejects a field outside its own range at write
time, the loader builds one beat entry per enabled row and skips a malformed one
rather than taking the schedule down, and beat still starts when the database is
unreachable. The layout mirrors the engine it tests -- pure logic first, then the
loader, then the model and admin.
"""

import logging
import types

import pytest
from celery.schedules import crontab
from django.contrib import admin
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.urls import reverse

from core import audit, beat
from core.admin import ScheduleConfigAdmin
from core.beat import load_beat_schedule
from core.models import ScheduleConfig
from core.schedules import cron_expression, validate_crontab

pytestmark = pytest.mark.django_db


@pytest.fixture
def events():
    """Capture every audit event for the duration of one test."""
    captured = []
    audit.set_audit_hook(lambda action, fields: captured.append((action, fields)))
    yield captured
    audit.set_audit_hook(None)


# --- validate_crontab (write time) -----------------------------------------


@pytest.mark.parametrize(
    'fields',
    [
        {'minute': '*', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*'},
        {'minute': '0', 'hour': '3', 'day_of_month': '1', 'month_of_year': '1', 'day_of_week': '0'},
        {'minute': '*/5', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*'},
        {'minute': '0', 'hour': '9-17', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '1-5'},
        {'minute': '0,15,30,45', 'hour': '*', 'day_of_month': '1,15', 'month_of_year': '*', 'day_of_week': '*'},
        {'minute': '0', 'hour': '0', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '7'},
        {'minute': '*/15', 'hour': '9-17/2', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*'},
    ],
)
def test_valid_crontabs_pass(fields):
    validate_crontab(fields)


@pytest.mark.parametrize(
    'fields',
    [
        {'minute': '60', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*'},  # minute > 59
        {'minute': '*', 'hour': '24', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*'},  # hour > 23
        {'minute': '*', 'hour': '*', 'day_of_month': '0', 'month_of_year': '*', 'day_of_week': '*'},  # dom < 1
        {'minute': '*', 'hour': '*', 'day_of_month': '*', 'month_of_year': '13', 'day_of_week': '*'},  # month > 12
        {'minute': '*', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '8'},  # dow > 7
        {'minute': 'abc', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*'},  # not a number
        {'minute': '5-1', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*'},  # descending
        {'minute': '*/0', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*'},  # zero step
        {'minute': '*/x', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*'},  # bad step
        {'minute': '', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*'},  # empty
        {'min': '*', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*', 'day_of_week': '*'},  # unknown field
        {'minute': '*', 'hour': '*', 'day_of_month': '*', 'month_of_year': '*'},  # missing field
        None,  # not a mapping
        '*/5 * * * *',  # not a mapping
    ],
)
def test_invalid_crontabs_are_rejected(fields):
    with pytest.raises(ValueError):
        validate_crontab(fields)


def test_cron_expression_joins_the_five_fields_in_order():
    fields = {
        'minute': '30',
        'hour': '2',
        'day_of_month': '*',
        'month_of_year': '*',
        'day_of_week': '1',
    }
    assert cron_expression(fields) == '30 2 * * 1'


# --- load_beat_schedule (the loader) ---------------------------------------


@pytest.fixture
def without_trash_schedule():
    """Keep loader unit tests isolated from active maintenance schedules."""
    ScheduleConfig.objects.filter(enabled=True).update(enabled=False)


def make_schedule(name, **overrides):
    """Persist a schedule without ``full_clean``, so a bad row can be stored too."""
    defaults = {
        'task': 'll_project.tasks.heartbeat',
        'minute': '*/5',
        'hour': '*',
        'day_of_month': '*',
        'month_of_year': '*',
        'day_of_week': '*',
        'enabled': True,
    }
    defaults.update(overrides)
    config = ScheduleConfig(name=name, **defaults)
    config.save()
    return config


def test_no_enabled_rows_yields_an_empty_schedule(without_trash_schedule):
    assert load_beat_schedule() == {}


def test_an_enabled_row_becomes_a_beat_entry(without_trash_schedule):
    make_schedule('test.beat.entry', minute='30', hour='2', day_of_week='1')
    schedule = load_beat_schedule()

    assert set(schedule) == {'test.beat.entry'}
    entry = schedule['test.beat.entry']
    assert entry['task'] == 'll_project.tasks.heartbeat'
    assert isinstance(entry['schedule'], crontab)
    assert (entry['schedule'].minute, entry['schedule'].hour) == ({30}, {2})


def test_a_disabled_row_is_not_a_beat_entry(without_trash_schedule):
    make_schedule('off.entry', enabled=False)
    assert load_beat_schedule() == {}


def test_disabling_a_row_removes_its_beat_entry_after_reload():
    config = make_schedule('live.entry')
    assert 'live.entry' in load_beat_schedule()

    config.enabled = False
    config.save()

    # ``load_beat_schedule`` is what beat calls on reload; the row being gone from
    # its result is the phase's acceptance criterion.
    assert 'live.entry' not in load_beat_schedule()


def test_a_malformed_row_is_skipped_not_fatal(caplog, without_trash_schedule):
    make_schedule('good.entry')
    # ``minute='99'`` skips ``ScheduleConfig.clean`` (raw ``save``) and makes
    # ``crontab`` raise, so the loader must skip this row and keep the rest.
    make_schedule('bad.entry', minute='99')

    with caplog.at_level(logging.WARNING, logger='core.beat'):
        schedule = load_beat_schedule()

    assert set(schedule) == {'good.entry'}
    assert any('bad.entry' in record.getMessage() for record in caplog.records)


def test_an_unreadable_table_yields_an_empty_schedule(monkeypatch, caplog):
    class _BrokenManager:
        def filter(self, **kwargs):
            raise RuntimeError('database is unreachable')

    monkeypatch.setattr(
        beat, 'ScheduleConfig', types.SimpleNamespace(objects=_BrokenManager())
    )

    with caplog.at_level(logging.WARNING, logger='core.beat'):
        assert load_beat_schedule() == {}
    assert any('no scheduled entries' in record.getMessage() for record in caplog.records)


# --- ScheduleConfig model ---------------------------------------------------


def test_crontab_fields_gathers_the_five_columns():
    config = ScheduleConfig(
        name='a.entry',
        minute='30',
        hour='2',
        day_of_month='1',
        month_of_year='*',
        day_of_week='1',
    )
    assert config.crontab_fields() == {
        'minute': '30',
        'hour': '2',
        'day_of_month': '1',
        'month_of_year': '*',
        'day_of_week': '1',
    }


def test_clean_rejects_an_invalid_crontab():
    config = ScheduleConfig(name='bad.entry', task='t', minute='99')
    with pytest.raises(ValidationError) as excinfo:
        config.full_clean()
    assert 'minute' in excinfo.value.message_dict


def test_clean_rejects_an_empty_task():
    config = ScheduleConfig(name='no.task', task='')
    with pytest.raises(ValidationError) as excinfo:
        config.full_clean()
    assert 'task' in excinfo.value.message_dict


def test_clean_rejects_a_task_with_whitespace():
    config = ScheduleConfig(name='ws.task', task='ll_project tasks heartbeat')
    with pytest.raises(ValidationError) as excinfo:
        config.full_clean()
    assert 'task' in excinfo.value.message_dict


def test_clean_accepts_a_valid_schedule():
    ScheduleConfig(
        name='ok.entry', task='ll_project.tasks.heartbeat', minute='30', hour='2'
    ).full_clean()


def test_str_shows_the_cron_and_state():
    config = ScheduleConfig(
        name='a.entry', task='t', minute='30', hour='2', day_of_week='1', enabled=True
    )
    assert '30 2 * * 1' in str(config)
    assert 'on' in str(config)
    config.enabled = False
    assert 'off' in str(config)


def test_saving_a_schedule_audits_it(events):
    make_schedule('audited.entry', minute='30', hour='2')
    writes = [event for event in events if event[0] == 'scheduleconfig.write']
    assert writes and writes[0][1]['name'] == 'audited.entry'
    assert writes[0][1]['enabled'] is True
    assert writes[0][1]['cron'] == '30 2 * * *'


def test_deleting_a_schedule_audits_it(events):
    config = make_schedule('del.entry')
    config.delete()
    assert any(
        event[0] == 'scheduleconfig.delete' and event[1]['name'] == 'del.entry'
        for event in events
    )


def test_initial_schedules_have_expected_activation_state():
    seeded = {row.name: row for row in ScheduleConfig.objects.all()}
    assert set(seeded) >= {
        'analytics.rollup',
        'analytics.weekly_report',
        'notifications.reminder_sweep',
        'platform.backup',
        'trash.purge',
        'attachments.sweep',
        'privacy.backup',
        'privacy.sweep',
    }
    for row in seeded.values():
        if row.name in {
            'trash.purge', 'attachments.sweep', 'analytics.rollup',
            'notifications.reminder_sweep', 'analytics.weekly_report',
            'analytics.retention_compute',
            'ai.quality_eval',
            'portability.cleanup',
            'privacy.backup', 'privacy.sweep',
            'productivity.pomodoro_sweep',
        }:
            assert row.enabled is True
            continue
        assert row.enabled is False
        # The seeded cadence is already past the write gate, so the phase that
        # enables the row does not first have to fix it.
        validate_crontab(row.crontab_fields())
    assert set(load_beat_schedule()) == {
        'trash.purge', 'attachments.sweep', 'analytics.rollup',
        'notifications.reminder_sweep', 'analytics.weekly_report',
        'analytics.retention_compute',
        'ai.quality_eval',
        'portability.cleanup',
        'privacy.backup', 'privacy.sweep', 'productivity.pomodoro_sweep',
    }
    assert seeded['notifications.reminder_sweep'].task == 'notifications.tasks.sweep_due_reviews'
    assert seeded['analytics.retention_compute'].task == 'analytics.tasks.compute_retention'


# --- ScheduleConfig admin ---------------------------------------------------


@pytest.fixture
def admin_client(client):
    user = User.objects.create_superuser('root', 'root@example.com', 'root-pass-123')
    client.force_login(user)
    return client


def add_url():
    return reverse('admin:core_scheduleconfig_add')


def change_url(config):
    return reverse('admin:core_scheduleconfig_change', args=[config.pk])


def test_schedule_config_is_registered_in_admin():
    assert ScheduleConfig in admin.site._registry
    assert isinstance(admin.site._registry[ScheduleConfig], ScheduleConfigAdmin)


def test_add_and_change_pages_render(admin_client):
    config = ScheduleConfig.objects.get(name='analytics.rollup')
    assert admin_client.get(add_url()).status_code == 200
    assert admin_client.get(change_url(config)).status_code == 200


def _payload(**overrides):
    payload = {
        'name': 'test.entry',
        'task': 'll_project.tasks.heartbeat',
        'minute': '30',
        'hour': '2',
        'day_of_month': '*',
        'month_of_year': '*',
        'day_of_week': '1',
        'enabled': 'on',
        'description': 'from the admin',
    }
    payload.update(overrides)
    return payload


def test_admin_creates_a_valid_schedule(admin_client):
    response = admin_client.post(add_url(), _payload())
    assert response.status_code == 302
    config = ScheduleConfig.objects.get(name='test.entry')
    assert config.enabled is True
    assert cron_expression(config.crontab_fields()) == '30 2 * * 1'


def test_admin_rejects_an_invalid_crontab(admin_client):
    response = admin_client.post(add_url(), _payload(minute='99'))
    assert response.status_code == 200
    assert not ScheduleConfig.objects.filter(name='test.entry').exists()


def test_admin_changelist_shows_the_cron(admin_client):
    response = admin_client.get(reverse('admin:core_scheduleconfig_changelist'))
    assert response.status_code == 200
    assert b'30 2 * * *' in response.content
