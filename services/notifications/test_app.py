"""Sender service contract and retry behavior tests, with no live mail calls."""

import io
import json
from pathlib import Path
from urllib.error import HTTPError

import pytest

from services.notifications import app


FIXTURE = {
    "idempotency_key": "42:2026-12-17:goal.reminder",
    "recipient": "learner@example.test",
    "subject": "Your study goal",
    "text": "A few minutes today.",
    "html": "<html><body><p>A few minutes today.</p></body></html>",
}


class Response:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


def call_app(
    monkeypatch, *, method="POST", path="/v1/send", token="shared", payload=FIXTURE
):
    monkeypatch.setenv("NOTIFICATIONS_SERVICE_TOKEN", "shared")
    body = json.dumps(payload).encode() if payload is not None else b"{"
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_LENGTH": str(len(body)),
        "HTTP_AUTHORIZATION": f"Bearer {token}" if token else "",
        "wsgi.input": io.BytesIO(body),
    }
    response = {}

    def start_response(status, headers):
        response["status"] = status
        response["headers"] = dict(headers)

    response["body"] = b"".join(app.application(environ, start_response))
    return response


def test_send_contract_schema_matches_service_fixture():
    schema_path = (
        Path(__file__).parents[2] / "contracts/notifications/v1/send.schema.json"
    )
    schema = json.loads(schema_path.read_text())
    assert set(schema["required"]) == set(FIXTURE)
    assert set(schema["properties"]) == set(FIXTURE)
    assert app._valid_payload(FIXTURE)
    assert not app._valid_payload({**FIXTURE, "unexpected": "ignored"})
    assert not app._valid_payload({**FIXTURE, "recipient": "not-an-email"})
    assert not app._valid_payload({**FIXTURE, "subject": ""})


def test_service_health_auth_method_and_payload_validation(monkeypatch):
    assert call_app(monkeypatch, method="GET", path="/health/")["status"] == "200 OK"
    assert call_app(monkeypatch, token="wrong")["status"] == "401 Unauthorized"
    assert call_app(monkeypatch, path="/unknown")["status"] == "404 Not Found"
    assert call_app(monkeypatch, payload=None)["status"] == "400 Bad Request"
    assert (
        call_app(monkeypatch, payload={**FIXTURE, "extra": True})["status"]
        == "422 Unprocessable Entity"
    )


def test_service_passes_rendered_payload_without_touching_orm(monkeypatch):
    captured = {}
    monkeypatch.setenv("NOTIFICATIONS_SERVICE_TOKEN", "shared")
    monkeypatch.setattr(
        app, "_postmark_send", lambda data: captured.update(data) or "pm-message-id"
    )
    result = call_app(monkeypatch)
    assert result["status"] == "200 OK"
    assert json.loads(result["body"]) == {
        "accepted": True,
        "provider_message_id": "pm-message-id",
    }
    assert captured["recipient"] == FIXTURE["recipient"]
    assert captured["text"] == FIXTURE["text"]
    assert captured["html"] == FIXTURE["html"]
    assert captured["idempotency_key"] == FIXTURE["idempotency_key"]


def test_postmark_rate_limit_retries_with_backoff(monkeypatch):
    monkeypatch.setenv("POSTMARK_SERVER_TOKEN", "server-token")
    monkeypatch.setenv("NOTIFICATIONS_FROM_EMAIL", "no-reply@example.test")
    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise HTTPError(request.full_url, 429, "rate limited", {}, io.BytesIO(b""))
        return Response({"ErrorCode": 0, "MessageID": "pm-123"})

    result = app._postmark_send(FIXTURE, opener=opener, sleep=sleeps.append)
    assert result == "pm-123"
    assert len(calls) == 2
    assert sleeps == [0.25]
    assert calls[0].get_header("X-postmark-server-token") == "server-token"


def test_postmark_ambiguous_transport_error_is_not_retried(monkeypatch):
    monkeypatch.setenv("POSTMARK_SERVER_TOKEN", "server-token")
    monkeypatch.setenv("NOTIFICATIONS_FROM_EMAIL", "no-reply@example.test")
    calls = []

    def opener(request, timeout):
        calls.append(request)
        raise TimeoutError("request timed out")

    with pytest.raises(app.ProviderError, match="outcome is unknown"):
        app._postmark_send(FIXTURE, opener=opener, sleep=lambda delay: None)
    assert len(calls) == 1


def test_postmark_configuration_and_response_failures(monkeypatch):
    monkeypatch.delenv("POSTMARK_SERVER_TOKEN", raising=False)
    monkeypatch.delenv("NOTIFICATIONS_FROM_EMAIL", raising=False)
    with pytest.raises(app.ProviderError, match="not configured"):
        app._postmark_send(FIXTURE)

    monkeypatch.setenv("POSTMARK_SERVER_TOKEN", "server-token")
    monkeypatch.setenv("NOTIFICATIONS_FROM_EMAIL", "no-reply@example.test")

    class InvalidJson(Response):
        def read(self):
            return b"{"

    with pytest.raises(app.ProviderError, match="invalid JSON"):
        app._postmark_send(FIXTURE, opener=lambda *_a, **_kw: InvalidJson({}))
    with pytest.raises(app.ProviderError, match="rejected"):
        app._postmark_send(
            FIXTURE,
            opener=lambda *_a, **_kw: Response({"ErrorCode": 10, "Message": "bad"}),
        )


def test_postmark_non_rate_limit_is_not_retried(monkeypatch):
    monkeypatch.setenv("POSTMARK_SERVER_TOKEN", "server-token")
    monkeypatch.setenv("NOTIFICATIONS_FROM_EMAIL", "no-reply@example.test")
    calls = []

    def opener(request, timeout):
        calls.append(request)
        raise HTTPError(request.full_url, 503, "unavailable", {}, io.BytesIO(b""))

    with pytest.raises(app.ProviderError, match="HTTP 503"):
        app._postmark_send(FIXTURE, opener=opener)
    assert len(calls) == 1


def test_postmark_rate_limit_stops_after_bounded_attempts(monkeypatch):
    monkeypatch.setenv("POSTMARK_SERVER_TOKEN", "server-token")
    monkeypatch.setenv("NOTIFICATIONS_FROM_EMAIL", "no-reply@example.test")
    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(request)
        raise HTTPError(request.full_url, 429, "rate limited", {}, io.BytesIO(b""))

    with pytest.raises(app.ProviderError, match="temporarily unavailable"):
        app._postmark_send(FIXTURE, opener=opener, sleep=sleeps.append)
    assert len(calls) == 3
    assert sleeps == [0.25, 0.5]


def test_service_reports_invalid_length_size_and_provider_failure(monkeypatch):
    monkeypatch.setenv("NOTIFICATIONS_SERVICE_TOKEN", "shared")
    environ = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": "/v1/send",
        "CONTENT_LENGTH": "bad",
        "HTTP_AUTHORIZATION": "Bearer shared",
        "wsgi.input": io.BytesIO(b"{}"),
    }
    statuses = []
    assert b"invalid_length" in b"".join(
        app.application(environ, lambda status, _headers: statuses.append(status))
    )
    assert statuses == ["400 Bad Request"]

    environ["CONTENT_LENGTH"] = str(app.MAX_BODY_BYTES + 1)
    statuses.clear()
    assert b"invalid_size" in b"".join(
        app.application(environ, lambda status, _headers: statuses.append(status))
    )
    assert statuses == ["413 Payload Too Large"]

    monkeypatch.setattr(
        app,
        "_postmark_send",
        lambda _payload: (_ for _ in ()).throw(app.ProviderError("down")),
    )
    response = call_app(monkeypatch)
    assert response["status"] == "502 Bad Gateway"
    assert json.loads(response["body"]) == {"error": "delivery_failed"}


def test_gunicorn_wsgi_target_exports_the_application():
    from services.notifications.wsgi import application

    assert application is app.application
