"""Small WSGI JSON service that hands rendered mail to Postmark.

The service knows only its JSON contract and environment configuration. It
does not import Django, models, templates, or the application database.
"""

import hmac
import json
import logging
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)
MAX_BODY_BYTES = 160_000
EMAIL_RE = re.compile(r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$")
REQUIRED_FIELDS = {"idempotency_key", "recipient", "subject", "text", "html"}


class ProviderError(Exception):
    """A provider refused or could not accept the rendered message."""


def _json_response(start_response, status, payload):
    body = json.dumps(payload, separators=(",", ":")).encode()
    start_response(
        status,
        [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
        ],
    )
    return [body]


def _valid_payload(payload):
    if not isinstance(payload, dict) or set(payload) != REQUIRED_FIELDS:
        return False
    if not isinstance(payload["recipient"], str) or not EMAIL_RE.fullmatch(
        payload["recipient"]
    ):
        return False
    limits = {
        "idempotency_key": 200,
        "recipient": 254,
        "subject": 255,
        "text": 20_000,
        "html": 50_000,
    }
    for key, maximum in limits.items():
        value = payload[key]
        if not isinstance(value, str) or not value or len(value) > maximum:
            return False
    return True


def _postmark_send(payload, *, opener=urlopen, sleep=time.sleep, attempts=3):
    token = os.environ.get("POSTMARK_SERVER_TOKEN", "")
    sender = os.environ.get("NOTIFICATIONS_FROM_EMAIL", "")
    if not token or not sender:
        raise ProviderError("provider is not configured")
    body = json.dumps(
        {
            "From": sender,
            "To": payload["recipient"],
            "Subject": payload["subject"],
            "TextBody": payload["text"],
            "HtmlBody": payload["html"],
            "MessageStream": os.environ.get("POSTMARK_MESSAGE_STREAM", "outbound"),
            "Metadata": {"delivery_id": payload["idempotency_key"]},
        }
    ).encode()
    request = Request(
        "https://api.postmarkapp.com/email",
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Postmark-Server-Token": token,
        },
        method="POST",
    )
    last_error = None
    for attempt in range(attempts):
        try:
            with opener(request, timeout=10) as response:
                try:
                    result = json.loads(response.read())
                except (ValueError, UnicodeDecodeError) as exc:
                    raise ProviderError("provider returned invalid JSON") from exc
            if (
                not isinstance(result, dict)
                or result.get("ErrorCode") != 0
                or not result.get("MessageID")
            ):
                raise ProviderError("provider rejected the message")
            return result["MessageID"]
        except HTTPError as exc:
            last_error = exc
            # Postmark does not support idempotency keys. Retry only explicit
            # rate-limit rejections; timeouts and 5xx responses have an
            # ambiguous outcome and must not risk sending the email twice.
            if exc.code != 429:
                raise ProviderError(f"provider returned HTTP {exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ProviderError("provider outcome is unknown") from exc
        if attempt + 1 < attempts:
            sleep(0.25 * (2**attempt))
    raise ProviderError("provider temporarily unavailable") from last_error


def application(environ, start_response):
    """Serve health and authenticated `/v1/send` requests."""
    method = environ.get("REQUEST_METHOD", "GET").upper()
    path = environ.get("PATH_INFO", "/")
    if method == "GET" and path == "/health/":
        return _json_response(start_response, "200 OK", {"status": "ok"})
    if method != "POST" or path != "/v1/send":
        return _json_response(start_response, "404 Not Found", {"error": "not_found"})
    shared_token = os.environ.get("NOTIFICATIONS_SERVICE_TOKEN", "")
    authorization = environ.get("HTTP_AUTHORIZATION", "")
    scheme, _, supplied_token = authorization.partition(" ")
    if (
        scheme.lower() != "bearer"
        or not shared_token
        or not hmac.compare_digest(supplied_token, shared_token)
    ):
        return _json_response(
            start_response, "401 Unauthorized", {"error": "unauthorized"}
        )
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return _json_response(
            start_response, "400 Bad Request", {"error": "invalid_length"}
        )
    if length < 1 or length > MAX_BODY_BYTES:
        return _json_response(
            start_response, "413 Payload Too Large", {"error": "invalid_size"}
        )
    try:
        payload = json.loads(environ["wsgi.input"].read(length))
    except (KeyError, ValueError, UnicodeDecodeError):
        return _json_response(
            start_response, "400 Bad Request", {"error": "invalid_json"}
        )
    if not _valid_payload(payload):
        return _json_response(
            start_response, "422 Unprocessable Entity", {"error": "invalid_payload"}
        )
    try:
        message_id = _postmark_send(payload)
    except ProviderError as exc:
        logger.warning("notification delivery failed: %s", exc)
        return _json_response(
            start_response, "502 Bad Gateway", {"error": "delivery_failed"}
        )
    return _json_response(
        start_response,
        "200 OK",
        {
            "accepted": True,
            "provider_message_id": str(message_id),
        },
    )
