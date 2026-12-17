"""Contract client tests with a mocked sender boundary."""

import json
from urllib.error import HTTPError

import pytest
from django.test import override_settings

from notifications.client import NotificationServiceError, deliver


class Response:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


PAYLOAD = {
    "idempotency_key": "42:2026-12-17:goal.reminder",
    "recipient": "learner@example.test",
    "subject": "Study",
    "text": "Study now",
    "html": "<p>Study now</p>",
}


def test_delivery_client_sends_contract_and_returns_provider_id(monkeypatch):
    monkeypatch.setenv("NOTIFICATIONS_SERVICE_URL", "https://sender.example.test/")
    monkeypatch.setenv("NOTIFICATIONS_SERVICE_TOKEN", "shared-token")
    captured = {}

    def opener(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return Response({"accepted": True, "provider_message_id": "provider-123"})

    assert deliver(**PAYLOAD, opener=opener) == "provider-123"
    request = captured["request"]
    assert request.full_url == "https://sender.example.test/v1/send"
    assert request.get_header("Authorization") == "Bearer shared-token"
    assert json.loads(request.data) == PAYLOAD
    assert captured["timeout"] == 12


def test_delivery_client_rejects_missing_configuration(monkeypatch):
    monkeypatch.delenv("NOTIFICATIONS_SERVICE_URL", raising=False)
    monkeypatch.delenv("NOTIFICATIONS_SERVICE_TOKEN", raising=False)
    with pytest.raises(NotificationServiceError, match="not configured"):
        deliver(**PAYLOAD)


def test_delivery_client_requires_tls_outside_debug(monkeypatch):
    monkeypatch.setenv("NOTIFICATIONS_SERVICE_URL", "http://sender.example.test")
    monkeypatch.setenv("NOTIFICATIONS_SERVICE_TOKEN", "shared-token")
    with override_settings(DEBUG=False), pytest.raises(
        NotificationServiceError, match="HTTPS"
    ):
        deliver(**PAYLOAD)


@pytest.mark.parametrize(
    "opener,match",
    [
        (lambda *_args, **_kwargs: Response({"accepted": False}), "invalid response"),
        (lambda *_args, **_kwargs: Response([]), "invalid response"),
    ],
)
def test_delivery_client_rejects_invalid_sender_response(monkeypatch, opener, match):
    monkeypatch.setenv("NOTIFICATIONS_SERVICE_URL", "https://sender.example.test")
    monkeypatch.setenv("NOTIFICATIONS_SERVICE_TOKEN", "shared-token")
    with pytest.raises(NotificationServiceError, match=match):
        deliver(**PAYLOAD, opener=opener)


def test_delivery_client_wraps_transport_failures(monkeypatch):
    monkeypatch.setenv("NOTIFICATIONS_SERVICE_URL", "https://sender.example.test")
    monkeypatch.setenv("NOTIFICATIONS_SERVICE_TOKEN", "shared-token")

    def opener(*_args, **_kwargs):
        raise HTTPError("https://sender.example.test/v1/send", 502, "bad gateway", {}, None)

    with pytest.raises(NotificationServiceError, match="request failed"):
        deliver(**PAYLOAD, opener=opener)
