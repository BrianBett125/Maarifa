"""Tests for Vercel eager Celery execution and token-protected cron runner."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from django.test import override_settings
from django.urls import reverse

from analytics.observability import health_checks
from core import cron_views

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.django_db
def test_cron_requires_valid_bearer_secret(client, monkeypatch):
    url = reverse('cron_run')
    monkeypatch.delenv('CRON_SECRET', raising=False)
    assert client.get(url).status_code == 401

    monkeypatch.setenv('CRON_SECRET', 'super-secret-cron-token')
    assert client.get(url).status_code == 401
    assert client.get(url, HTTP_AUTHORIZATION='Bearer wrong-token').status_code == 401


@pytest.mark.django_db
def test_cron_runs_all_or_selected_jobs_and_isolates_failures(client, monkeypatch):
    url = reverse('cron_run')
    monkeypatch.setenv('CRON_SECRET', 'super-secret-cron-token')
    auth = {'HTTP_AUTHORIZATION': 'Bearer super-secret-cron-token'}

    ok_task = SimpleNamespace(run=MagicMock())
    monkeypatch.setattr(cron_views, '_load_job', lambda _target: ok_task)

    resp = client.get(url, **auth)
    assert resp.status_code == 200
    data = resp.json()
    assert data['status'] == 'ok'
    assert set(data['results'].keys()) == set(cron_views.CRON_JOBS.keys())
    assert ok_task.run.call_count == len(cron_views.CRON_JOBS)

    ok_task.run.reset_mock()
    single = client.post(f'{url}?job=sweep_pomodoros', **auth)
    assert single.status_code == 200
    assert single.json() == {'status': 'ok', 'results': {'sweep_pomodoros': 'ok'}}
    assert ok_task.run.call_count == 1

    unknown = client.get(f'{url}?job=does_not_exist', **auth)
    assert unknown.status_code == 404

    def flaky_loader(target):
        if 'purge_trash' in target:
            def boom():
                raise RuntimeError('boom')
            return SimpleNamespace(run=boom)
        return SimpleNamespace(run=lambda: None)

    monkeypatch.setattr(cron_views, '_load_job', flaky_loader)
    partial = client.get(url, **auth)
    assert partial.status_code == 500
    body = partial.json()
    assert body['status'] == 'error'
    assert body['results']['purge_trash'] == 'error'
    assert body['results']['sweep_pomodoros'] == 'ok'


@pytest.mark.django_db
def test_health_checks_reports_worker_ok_when_eager():
    with override_settings(CELERY_TASK_ALWAYS_EAGER=True):
        checks = health_checks()
    assert checks['worker'] is True


def test_vercel_defaults_celery_always_eager_true():
    code = (
        'import django, json; django.setup(); '
        'from django.conf import settings; '
        'print(json.dumps(settings.CELERY_TASK_ALWAYS_EAGER))'
    )
    import os
    env = os.environ.copy()
    env['DJANGO_SECRET_KEY'] = 'pytest-deploy-check-key-9f3c1a7e5b2d8046c9f1a3e7b5d20846'
    env['DJANGO_SETTINGS_MODULE'] = 'll_project.settings'
    env['VERCEL'] = '1'
    env.pop('CELERY_TASK_ALWAYS_EAGER', None)
    result = subprocess.run(
        [sys.executable, '-c', code],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) is True


def test_vercel_json_configures_daily_cron():
    config = json.loads((PROJECT_ROOT / 'vercel.json').read_text(encoding='utf-8'))
    assert config['crons'] == [{'path': '/cron/run/', 'schedule': '0 3 * * *'}]
