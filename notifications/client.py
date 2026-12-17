"""Web application client for the standalone sender contract."""

import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings as django_settings


class NotificationServiceError(RuntimeError):
    """The sender service could not accept a contract request."""


def deliver(*, idempotency_key, recipient, subject, text, html, opener=urlopen):
    """Send one fully rendered message to the configured service endpoint."""
    base = os.environ.get("NOTIFICATIONS_SERVICE_URL", "").rstrip("/")
    token = os.environ.get("NOTIFICATIONS_SERVICE_TOKEN", "")
    if not base or not token:
        raise NotificationServiceError("notification sender is not configured")
    if not django_settings.DEBUG and not base.startswith("https://"):
        raise NotificationServiceError("notification service URL must use HTTPS")
    request_body = json.dumps(
        {
            "idempotency_key": idempotency_key,
            "recipient": recipient,
            "subject": subject,
            "text": text,
            "html": html,
        }
    ).encode()
    request = Request(
        f"{base}/v1/send",
        data=request_body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with opener(request, timeout=12) as response:
            result = json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        raise NotificationServiceError("notification sender request failed") from exc
    if (
        not isinstance(result, dict)
        or result.get("accepted") is not True
        or not result.get("provider_message_id")
    ):
        raise NotificationServiceError(
            "notification sender returned an invalid response"
        )
    return str(result["provider_message_id"])[:200]
