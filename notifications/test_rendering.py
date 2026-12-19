"""Template rendering tests for the email contract boundary."""

from datetime import date, datetime, timezone

import pytest
from django.contrib.auth.models import User
from django.test import override_settings

from core.models import NotificationTemplate
from core.notifications import RenderedNotification
from notifications.models import NotificationAddress, ReminderDelivery
from notifications.rendering import rendered_email
from notifications.tasks import deliver_reminder, send_verification

pytestmark = pytest.mark.django_db


def test_rendered_email_escapes_html_and_preserves_plain_text():
    NotificationTemplate.objects.update_or_create(
        key="test.escaped_email",
        defaults={
            "channel": "email",
            "subject": "Study {{ title }}",
            "body": "Hello {{ title }}\nsecond line",
            "variables": ["title"],
            "is_active": True,
        },
    )

    rendered = rendered_email(
        "test.escaped_email",
        {"title": "<script>alert(1)</script>"},
        recipient="reader@example.test",
        idempotency_key="user:day:kind",
    )

    assert rendered["text"] == "Hello <script>alert(1)</script>\nsecond line"
    assert "&lt;script&gt;" in rendered["html"]
    assert "<script>" not in rendered["html"]


def test_unknown_template_fails_softly_and_is_audited(monkeypatch):
    events = []
    monkeypatch.setattr(
        "notifications.rendering.audit_emit",
        lambda *a, **kw: events.append((a, kw)),
    )

    assert rendered_email(
        "missing.template",
        {},
        recipient="reader@example.test",
        idempotency_key="user:day:kind",
    ) is None
    assert events and events[0][0][0] == "notification.template.failed"
    assert events[0][1]["key"] == "missing.template"


def test_non_email_template_is_refused(monkeypatch):
    monkeypatch.setattr(
        "notifications.rendering.render_notification",
        lambda *_args, **_kwargs: RenderedNotification("push", "", "message"),
    )
    with pytest.raises(ValueError, match="not an email"):
        rendered_email(
            "push.message",
            {},
            recipient="reader@example.test",
            idempotency_key="user:day:kind",
        )


def test_send_verification_sends_current_address_only(monkeypatch):
    user = User.objects.create_user(
        "verify-owner", password="pass-12345", email="reader@example.test"
    )
    address = NotificationAddress.objects.create(user=user, email=user.email)
    sent = {}
    monkeypatch.setattr(
        "notifications.tasks.rendered_email",
        lambda _key, context, **kwargs: sent.update(context=context, **kwargs) or kwargs,
    )
    monkeypatch.setattr("notifications.tasks.deliver", lambda **payload: "provider-1")

    assert send_verification.run(user.pk, "https://maarifa.example.test/")
    address.refresh_from_db()
    assert address.verification_sent_at is not None
    assert sent["recipient"] == user.email
    assert sent["context"]["verify_url"].startswith(
        "https://maarifa.example.test/notifications/verify/"
    )


def test_send_verification_fails_softly_when_template_is_missing(monkeypatch):
    user = User.objects.create_user(
        "verify-missing", password="pass-12345", email="reader@example.test"
    )
    NotificationAddress.objects.create(user=user, email=user.email)
    monkeypatch.setattr("notifications.tasks.rendered_email", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        "notifications.tasks.deliver",
        lambda **_payload: pytest.fail("sender called without a rendered template"),
    )
    assert send_verification.run(user.pk, "https://maarifa.example.test/") is False


def test_delivery_refuses_if_public_origin_missing_in_production(monkeypatch):
    user = User.objects.create_user(
        "origin-owner", password="pass-12345", email="reader@example.test"
    )
    address = NotificationAddress.objects.create(
        user=user, email=user.email, verified_at=datetime.now(timezone.utc)
    )
    row = ReminderDelivery.objects.create(
        user=user, local_date=date(2026, 12, 17), kind="goal.reminder"
    )
    monkeypatch.setattr(
        "notifications.tasks.reminder_eligible",
        lambda _user: {"address": address, "local_date": row.local_date},
    )
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.setattr(
        "notifications.tasks.deliver",
        lambda **_payload: pytest.fail("sender called without a public HTTPS origin"),
    )

    with override_settings(DEBUG=False):
        assert not deliver_reminder.run(row.pk)
    row.refresh_from_db()
    assert row.failure_code == "public_origin_missing"
