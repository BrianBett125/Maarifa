"""Small process-local request metrics and readiness probes."""
import threading
from django.db import connection
from ll_project.health import check_cache

_lock = threading.Lock()
_requests = 0
_latency_seconds = 0.0


def record_request(duration):
    global _requests, _latency_seconds
    with _lock:
        _requests += 1
        _latency_seconds += duration


def request_metrics():
    with _lock:
        return _requests, _latency_seconds


def health_checks():
    checks = {'web': True}
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            checks['database'] = cursor.fetchone()[0] == 1
    except Exception:
        checks['database'] = False
    checks['redis'] = check_cache().ok
    from django.conf import settings as django_settings
    if getattr(django_settings, 'CELERY_TASK_ALWAYS_EAGER', False):
        checks['worker'] = True
    else:
        try:
            from ll_project.celery import app as celery_app
            replies = celery_app.control.inspect(timeout=1).ping() or {}
            checks['worker'] = bool(replies)
        except Exception:
            checks['worker'] = False
    return checks
