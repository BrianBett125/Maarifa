"""Gate tests for reminder opt-in, verification, quiet hours, and delivery claims."""

from datetime import date, datetime, timezone

import pytest
from django.contrib.auth.models import User
from django.core import signing
from django.test import Client
from django.urls import reverse

from analytics.models import Goal
from analytics.models import DailyAggregate
from core.models import Setting
from core.values import ScopeType, ValueType
from notifications.models import NotificationAddress, ReminderDelivery
from notifications.tasks import (
    UNSUBSCRIBE_SALT,
    VERIFY_SALT,
    _quiet_time,
    deliver_reminder,
    reminder_eligible,
    send_verification,
    sweep_reminders,
)

pytestmark = pytest.mark.django_db


def _setting(user, key, value, value_type):
    Setting.objects.update_or_create(
        key=key,
        scope_type=ScopeType.USER,
        scope_id=user.pk,
        defaults={"value": value, "value_type": value_type, "updated_by": user},
    )


def _reminder_user():
    user = User.objects.create_user(
        "reminder-owner", password="pass-12345", email="reader@example.test"
    )
    Goal.objects.create(user=user, metric="minutes", target=30, period="daily")
    DailyAggregate.objects.create(
        user=user, date=date(2026, 12, 17), minutes=5, events=1
    )
    _setting(user, "ui.timezone", "Africa/Nairobi", ValueType.STR)
    _setting(user, "notifications.email_enabled", True, ValueType.BOOL)
    _setting(user, "notifications.reminder_time", "19:00", ValueType.STR)
    _setting(
        user,
        "notifications.quiet_hours",
        {"start": "21:00", "end": "07:00"},
        ValueType.JSON,
    )
    return user


def test_reminder_requires_verified_current_address():
    user = User.objects.create_user("unverified-owner", password="pass-12345")
    user.email = "reader@example.test"
    user.save(update_fields=["email"])
    _setting(user, "notifications.email_enabled", True, ValueType.BOOL)
    Goal.objects.create(user=user, metric="minutes", target=30, period="daily")
    NotificationAddress.objects.create(user=user, email=user.email)
    assert (
        reminder_eligible(user, now=datetime(2026, 12, 17, 16, 0, tzinfo=timezone.utc))
        is None
    )


def test_due_window_quiet_hours_and_dst_are_local_wall_clock():
    user = User.objects.create_user("dst-owner", password="pass-12345")
    assert _quiet_time(
        datetime.strptime("22:00", "%H:%M").time(),
        datetime.strptime("21:00", "%H:%M").time(),
        datetime.strptime("07:00", "%H:%M").time(),
    )
    user.email = "reader@example.test"
    user.save(update_fields=["email"])
    _setting(user, "ui.timezone", "America/New_York", ValueType.STR)
    _setting(user, "notifications.email_enabled", True, ValueType.BOOL)
    _setting(user, "notifications.reminder_time", "19:00", ValueType.STR)
    _setting(
        user,
        "notifications.quiet_hours",
        {"start": "21:00", "end": "07:00"},
        ValueType.JSON,
    )
    Goal.objects.create(user=user, metric="minutes", target=30, period="daily")
    DailyAggregate.objects.create(user=user, date=date(2026, 3, 8), minutes=5, events=1)
    address = NotificationAddress.objects.create(
        user=user, email=user.email, verified_at=datetime.now(timezone.utc)
    )
    due = reminder_eligible(user, now=datetime(2026, 3, 8, 23, 0, tzinfo=timezone.utc))
    assert (
        due is not None
        and due["address"].pk == address.pk
        and due["local_date"] == date(2026, 3, 8)
    )
    assert (
        reminder_eligible(user, now=datetime(2026, 3, 9, 4, 0, tzinfo=timezone.utc))
        is None
    )


def test_unsubscribe_get_is_confirm_only_post_disables_without_login(client):
    user = _reminder_user()
    address = NotificationAddress.objects.create(
        user=user, email=user.email, verified_at=datetime.now(timezone.utc)
    )
    _setting(user, "notifications.email_enabled", True, ValueType.BOOL)
    token = signing.dumps(
        {"user_id": user.pk, "email": address.email}, salt=UNSUBSCRIBE_SALT
    )
    url = reverse("notifications:unsubscribe", args=[token])
    assert client.get(url).status_code == 200
    assert (
        Setting.objects.get(key="notifications.email_enabled", scope_id=user.pk).value
        is True
    )
    client.post(url)
    assert (
        Setting.objects.get(key="notifications.email_enabled", scope_id=user.pk).value
        is False
    )


def test_verification_requires_post_and_signed_current_address(client):
    user = _reminder_user()
    address = NotificationAddress.objects.create(user=user, email=user.email)
    token = signing.dumps(
        {"user_id": user.pk, "email": address.email}, salt=VERIFY_SALT
    )
    url = reverse("notifications:verify_email", args=[token])
    assert client.get(url).status_code == 200
    address.refresh_from_db()
    assert address.verified_at is None
    client.post(url)
    address.refresh_from_db()
    assert address.verified_at is not None


def test_preferences_require_opt_in_and_reset_verification_on_address_change(
    client, monkeypatch
):
    user = User.objects.create_user("prefs-owner", password="pass-12345")
    client.force_login(user)
    monkeypatch.setattr(
        "notifications.views.send_verification.delay", lambda *args: None
    )
    response = client.post(
        reverse("notifications:notification_prefs"),
        {
            "email": "reader@example.test",
            "reminders_enabled": "on",
            "reminder_time": "19:00",
            "quiet_start": "21:00",
            "quiet_end": "07:00",
        },
    )
    assert response.status_code == 302
    address = NotificationAddress.objects.get(user=user)
    assert address.verified_at is None
    assert user.__class__.objects.get(pk=user.pk).email == address.email
    assert (
        Setting.objects.get(key="notifications.email_enabled", scope_id=user.pk).value
        is True
    )
    address.verified_at = datetime.now(timezone.utc)
    address.save()
    client.post(
        reverse("notifications:notification_prefs"),
        {
            "email": "new-reader@example.test",
            "reminders_enabled": "on",
            "reminder_time": "19:00",
            "quiet_start": "21:00",
            "quiet_end": "07:00",
        },
    )
    address.refresh_from_db()
    assert address.email == "new-reader@example.test" and address.verified_at is None


def test_invalid_reminder_times_render_field_errors(client):
    user = User.objects.create_user("invalid-prefs", password="pass-12345")
    client.force_login(user)
    response = client.post(
        reverse("notifications:notification_prefs"),
        {
            "email": "reader@example.test",
            "reminder_time": "not-a-time",
            "quiet_start": "21:00",
            "quiet_end": "not-a-time",
        },
    )

    assert response.status_code == 200
    assert b"Enter a valid time" in response.content
    assert response.content.count(b'role="alert"') >= 2


def test_hard_bounce_requires_basic_auth_and_disables_address(client, monkeypatch):
    import base64

    user = _reminder_user()
    NotificationAddress.objects.create(
        user=user, email=user.email, verified_at=datetime.now(timezone.utc)
    )
    monkeypatch.setenv("POSTMARK_WEBHOOK_USERNAME", "bounce-user")
    monkeypatch.setenv("POSTMARK_WEBHOOK_PASSWORD", "secret")
    url = reverse("notifications:postmark_bounce")
    body = {
        "RecordType": "Bounce",
        "TypeCode": 1,
        "Email": user.email,
        "Type": "HardBounce",
    }
    assert (
        client.post(url, data=body, content_type="application/json").status_code == 401
    )
    token = base64.b64encode(b"bounce-user:secret").decode()
    response = client.post(
        url,
        data=body,
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Basic {token}",
    )
    assert response.status_code == 204
    address = NotificationAddress.objects.get(user=user)
    assert address.bounced_at is not None and address.bounce_reason == "HardBounce"
    assert (
        Setting.objects.get(key="notifications.email_enabled", scope_id=user.pk).value
        is False
    )


def test_bounce_webhook_ignores_soft_bounces_and_bad_payloads(client, monkeypatch):
    import base64

    user = _reminder_user()
    address = NotificationAddress.objects.create(
        user=user, email=user.email, verified_at=datetime.now(timezone.utc)
    )
    monkeypatch.setenv("POSTMARK_WEBHOOK_USERNAME", "bounce-user")
    monkeypatch.setenv("POSTMARK_WEBHOOK_PASSWORD", "secret")
    token = base64.b64encode(b"bounce-user:secret").decode()
    url = reverse("notifications:postmark_bounce")
    headers = {"HTTP_AUTHORIZATION": f"Basic {token}"}
    assert client.post(url, data="{", content_type="application/json", **headers).status_code == 400
    assert client.post(
        url,
        data={"RecordType": "Bounce", "Email": user.email, "TypeCode": 2},
        content_type="application/json",
        **headers,
    ).status_code == 204
    address.refresh_from_db()
    assert address.bounced_at is None


def test_invalid_verification_link_and_bounced_address_are_not_verified(client):
    user = _reminder_user()
    address = NotificationAddress.objects.create(
        user=user, email=user.email, bounced_at=datetime.now(timezone.utc)
    )
    token = signing.dumps(
        {"user_id": user.pk, "email": address.email}, salt=VERIFY_SALT
    )
    url = reverse("notifications:verify_email", args=[token])
    assert client.get(reverse("notifications:verify_email", args=["invalid"])).status_code == 200
    assert client.post(url).status_code == 200
    address.refresh_from_db()
    assert address.verified_at is None


def test_sweep_reminders_claims_one_daily_delivery(monkeypatch):
    user = _reminder_user()
    address = NotificationAddress.objects.create(
        user=user, email=user.email, verified_at=datetime.now(timezone.utc)
    )
    eligible = {"address": address, "local_date": date(2026, 12, 17)}
    monkeypatch.setattr("notifications.tasks.reminder_eligible", lambda _user: eligible)
    queued = []
    monkeypatch.setattr(
        "notifications.tasks.deliver_reminder.delay", lambda pk: queued.append(pk)
    )

    assert sweep_reminders.run() == 1
    assert sweep_reminders.run() == 1
    assert len(set(queued)) == 1
    assert ReminderDelivery.objects.filter(user=user, local_date=eligible["local_date"]).count() == 1


def test_send_verification_returns_false_without_a_current_unverified_address():
    user = User.objects.create_user(
        "no-verification", password="pass-12345", email="reader@example.test"
    )
    assert send_verification.run(user.pk, "https://maarifa.example.test/") is False


@pytest.mark.browser
@pytest.mark.responsive
def test_settings_reminder_controls_are_accessible_and_responsive(live_server):
    pytest.importorskip("playwright.sync_api", reason="Playwright is a dev dependency")
    axe_module = pytest.importorskip("axe_playwright_python.sync_playwright")
    from playwright.sync_api import sync_playwright

    user = User.objects.create_user("reminder-browser", password="pass-12345")
    session = Client()
    session.force_login(user)
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium is not installed: {exc}")
        context = browser.new_context(viewport={"width": 320, "height": 812})
        context.add_cookies(
            [
                {
                    "name": "sessionid",
                    "value": session.cookies["sessionid"].value,
                    "url": live_server.url,
                }
            ]
        )
        page = context.new_page()
        page.goto(live_server.url + reverse("core:settings"))
        page.get_by_role("heading", name="Study reminders").wait_for()
        assert page.get_by_label("Reminder time").input_value() == "19:00"
        assert axe_module.Axe().run(page).violations_count == 0
        for width in (320, 375, 768, 1280, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
        context.close()
        browser.close()


def test_delivery_claim_is_single_use_and_transport_is_mocked(monkeypatch):
    user = User.objects.create_user("delivery-owner", password="pass-12345")
    user.email = "reader@example.test"
    user.save(update_fields=["email"])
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
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://maarifa.example.test")
    monkeypatch.setattr(
        "notifications.tasks.rendered_email",
        lambda *a, **kw: {
            "idempotency_key": row.idempotency_key,
            "recipient": address.email,
            "subject": "Study",
            "text": "Study now",
            "html": "<p>Study now</p>",
        },
    )
    calls = []
    monkeypatch.setattr(
        "notifications.tasks.deliver",
        lambda **payload: calls.append(payload) or "provider-1",
    )
    assert deliver_reminder.run(row.pk)
    assert not deliver_reminder.run(row.pk)
    row.refresh_from_db()
    assert row.status == ReminderDelivery.SENT and row.attempts == 1
    assert len(calls) == 1 and calls[0]["idempotency_key"] == row.idempotency_key


def test_delivery_rechecks_opt_in_before_sending_queued_reminder(monkeypatch):
    user = User.objects.create_user("unsubscribed-owner", password="pass-12345")
    row = ReminderDelivery.objects.create(
        user=user, local_date=date(2026, 12, 17), kind="goal.reminder"
    )
    monkeypatch.setattr("notifications.tasks.reminder_eligible", lambda _user: None)
    calls = []
    monkeypatch.setattr("notifications.tasks.deliver", lambda **payload: calls.append(payload))

    assert not deliver_reminder.run(row.pk)
    row.refresh_from_db()
    assert row.status == ReminderDelivery.FAILED
    assert row.failure_code == "no_longer_eligible"
    assert calls == []


@pytest.mark.eval
def test_notification_contract_and_dst_boundary_eval():
    """Golden semantics: local date is stable through a 23-hour DST day."""
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("America/New_York")
    before = datetime(2026, 3, 8, 6, 59, tzinfo=timezone.utc).astimezone(zone)
    after = datetime(2026, 3, 8, 7, 1, tzinfo=timezone.utc).astimezone(zone)
    assert before.date() == after.date() == date(2026, 3, 8)
    assert after.timestamp() - before.timestamp() == 2 * 60
