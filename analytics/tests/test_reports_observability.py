from datetime import date

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from analytics.models import DailyAggregate, Report
from analytics.reports import generate_report, report_payload

pytestmark = pytest.mark.django_db


def test_weekly_report_uses_daily_aggregates_and_is_idempotent(user):
    DailyAggregate.objects.create(user=user, date=date(2026, 12, 7), minutes=42, events=2, entries_written=1)
    DailyAggregate.objects.create(user=user, date=date(2026, 12, 8), minutes=18, events=1, entries_written=2)
    payload = report_payload(user, date(2026, 12, 7), date(2026, 12, 13))
    assert payload == {'minutes': 60, 'active_days': 2, 'entries': 3, 'completion_changes': 0, 'streak': 0, 'top_tags': [], 'due_reviews': 0, 'consistency_score': 2 / 7, 'period_start': '2026-12-07', 'period_end': '2026-12-13'}
    first = generate_report(user, date(2026, 12, 7), date(2026, 12, 13))
    second = generate_report(user, date(2026, 12, 7), date(2026, 12, 13))
    assert first.pk == second.pk
    assert Report.objects.filter(user=user).count() == 1


def test_reports_are_owner_scoped_and_flagged(user):
    report = Report.objects.create(user=user, kind='weekly', period_start=date(2026, 12, 7), period_end=date(2026, 12, 13), payload={})
    client = Client()
    client.force_login(user)
    flag = __import__('core.models', fromlist=['FeatureFlag']).FeatureFlag.objects.get(key='weekly_reports')
    flag.enabled = False
    flag.save()
    assert client.get(reverse('analytics:report', args=[report.pk])).status_code == 404
    flag.enabled = True
    flag.save()
    assert client.get(reverse('analytics:report', args=[report.pk])).status_code == 200
    other = User.objects.create_user(username='other-user', password='pass-12345')
    client.force_login(other)
    assert client.get(reverse('analytics:report', args=[report.pk])).status_code == 404


def test_metrics_requires_configured_bearer_token(settings):
    import os
    os.environ.pop('METRICS_TOKEN', None)
    client = Client()
    assert client.get(reverse('analytics:metrics')).status_code == 401
    os.environ['METRICS_TOKEN'] = 'secret-test-token'
    try:
        assert client.get(reverse('analytics:metrics'), HTTP_AUTHORIZATION='Bearer secret-test-token').status_code == 200
    finally:
        os.environ.pop('METRICS_TOKEN', None)


def test_health_ready_reports_dependencies(monkeypatch):
    monkeypatch.setattr('analytics.observability.health_checks', lambda: {'web': True, 'database': True, 'redis': False, 'worker': True})
    response = Client().get(reverse('analytics:health_ready'))
    assert response.status_code == 503
    assert response.json()['checks']['redis'] is False


def test_report_email_requires_verified_opt_in_and_claims_once(user, monkeypatch):
    from django.utils import timezone
    from notifications.models import NotificationAddress, ReminderDelivery
    from analytics.tasks import deliver_weekly_report
    report = Report.objects.create(user=user, kind='weekly', period_start=date(2026, 12, 7), period_end=date(2026, 12, 13), payload={'entries': 2, 'minutes': 40})
    address = NotificationAddress.objects.create(user=user, email=user.email, verified_at=timezone.now())
    monkeypatch.setattr('core.config.settings.get', lambda *args, **kwargs: True)
    sent = []
    monkeypatch.setattr('notifications.client.deliver', lambda **message: sent.append(message) or 'provider-1')
    assert deliver_weekly_report.run(report.pk) is True
    assert deliver_weekly_report.run(report.pk) is True
    assert len(sent) == 1
    delivery = ReminderDelivery.objects.get(user=user, kind='weekly.report')
    assert delivery.status == ReminderDelivery.SENT
    address.bounced_at = timezone.now()
    address.save()
