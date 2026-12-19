"""Render data-backed notification text into the sender wire payload."""

from html import escape

from core.audit import emit as audit_emit
from core.config import NotificationNotConfigured, render_notification
from core.notifications import TemplateRenderError


def rendered_email(template_key, context, *, recipient, idempotency_key, user=None):
    try:
        locale = None
        if user is not None:
            from core.preferences import preferences_for

            locale = preferences_for(user)["language"]
        message = render_notification(template_key, context, locale=locale)
    except (NotificationNotConfigured, TemplateRenderError, ValueError) as exc:
        audit_emit(
            "notification.template.failed",
            key=template_key,
            error=type(exc).__name__,
        )
        return None
    if message.channel != "email":
        raise ValueError("notification template is not an email template")
    paragraphs = "".join(
        f"<p>{escape(part).replace(chr(10), '<br>')}</p>"
        for part in message.body.strip().split("\n\n")
    )
    html = (
        '<!doctype html><html><body style="margin:0;padding:24px;'
        'font-family:Arial,sans-serif;line-height:1.5;color:#17352a">'
        f"{paragraphs}</body></html>"
    )
    return {
        "idempotency_key": idempotency_key,
        "recipient": recipient,
        "subject": message.subject,
        "text": message.body,
        "html": html,
    }
