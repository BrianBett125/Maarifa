"""Opt-in notification controls, signed links, and provider feedback."""

import base64
import binascii
import hmac
import json
import os
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from core.models import Setting
from core.values import ScopeType, ValueType

from .forms import NotificationPreferencesForm
from .models import NotificationAddress
from .tasks import UNSUBSCRIBE_SALT, VERIFY_SALT, send_verification


def _setting(user, key, value, value_type):
    Setting.objects.update_or_create(
        key=key,
        scope_type=ScopeType.USER,
        scope_id=user.pk,
        defaults={"value": value, "value_type": value_type, "updated_by": user},
    )


@login_required
@require_POST
def notification_prefs(request):
    form = NotificationPreferencesForm(request.POST)
    if not form.is_valid():
        from core.preference_views import settings_context

        return render(
            request,
            "core/settings.html",
            settings_context(
                request.user,
                notification_form=form,
            ),
        )
    values = form.cleaned_data
    user = request.user
    old_email = user.email.strip()
    new_email = values["email"].strip()
    address = NotificationAddress.objects.filter(user=user).first()
    email_changed = old_email.casefold() != new_email.casefold()
    if email_changed:
        user.email = new_email
        user.save(update_fields=["email"])
    if new_email:
        if address is None:
            address = NotificationAddress(user=user, email=new_email)
        else:
            address.set_email(new_email)
        address.save()
    elif address is not None:
        address.delete()
    enabled = bool(values["reminders_enabled"] and new_email)
    _setting(user, "notifications.email_enabled", enabled, ValueType.BOOL)
    _setting(
        user,
        "notifications.reminder_time",
        values["reminder_time"].strftime("%H:%M"),
        ValueType.STR,
    )
    _setting(
        user,
        "notifications.quiet_hours",
        {
            "start": values["quiet_start"].strftime("%H:%M"),
            "end": values["quiet_end"].strftime("%H:%M"),
        },
        ValueType.JSON,
    )
    if address and not address.verified_at and new_email:
        now = timezone.now()
        can_send = (
            email_changed
            or not address.verification_sent_at
            or now - address.verification_sent_at >= timedelta(minutes=1)
        )
        if can_send:
            address.verification_sent_at = now
            address.save(update_fields=["verification_sent_at", "updated_at"])
            transaction.on_commit(
                lambda: send_verification.delay(
                    user.pk, request.build_absolute_uri("/")
                )
            )
            messages.info(
                request,
                _(
                    "Check your email for a verification link before reminders can begin."
                ),
            )
    else:
        messages.success(request, _("Notification preferences saved."))
    return redirect("core:settings")


@require_http_methods(["GET", "POST"])
def verify_email(request, token):
    try:
        payload = signing.loads(token, salt=VERIFY_SALT, max_age=3 * 24 * 60 * 60)
        user = get_user_model().objects.get(
            pk=payload["user_id"], email__iexact=payload["email"]
        )
        address = NotificationAddress.objects.get(
            user=user, email__iexact=payload["email"]
        )
    except (
        signing.BadSignature,
        signing.SignatureExpired,
        KeyError,
        TypeError,
        ValueError,
        ObjectDoesNotExist,
    ):
        address = None
    if request.method == "POST" and address and not address.bounced_at:
        address.verified_at = address.verified_at or timezone.now()
        address.save(update_fields=["verified_at", "updated_at"])
        return render(request, "notifications/verify_done.html", {"verified": True})
    return render(
        request,
        "notifications/verify_email.html",
        {"valid": bool(address and not address.bounced_at), "token": token},
    )


@require_http_methods(["GET", "POST"])
def unsubscribe(request, token):
    try:
        payload = signing.loads(token, salt=UNSUBSCRIBE_SALT)
        address = NotificationAddress.objects.get(
            user_id=payload["user_id"], email__iexact=payload["email"]
        )
    except (signing.BadSignature, KeyError, TypeError, ValueError, ObjectDoesNotExist):
        address = None
    if request.method == "POST" and address:
        _setting(address.user, "notifications.email_enabled", False, ValueType.BOOL)
        return render(
            request, "notifications/unsubscribed.html", {"unsubscribed": True}
        )
    return render(
        request,
        "notifications/unsubscribe.html",
        {"valid": address is not None, "token": token},
    )


@csrf_exempt
@require_POST
def postmark_bounce(request):
    """Accept authenticated, idempotent bounce events without storing content."""
    expected_user = os.environ.get("POSTMARK_WEBHOOK_USERNAME", "")
    expected_password = os.environ.get("POSTMARK_WEBHOOK_PASSWORD", "")
    header = request.META.get("HTTP_AUTHORIZATION", "")
    try:
        scheme, encoded = header.split(" ", 1)
        supplied_user, supplied_password = (
            base64.b64decode(encoded, validate=True).decode().split(":", 1)
        )
    except (ValueError, UnicodeDecodeError, binascii.Error):
        return HttpResponse(status=401)
    if (
        scheme.lower() != "basic"
        or not expected_user
        or not expected_password
        or not (
            hmac.compare_digest(supplied_user, expected_user)
            and hmac.compare_digest(supplied_password, expected_password)
        )
    ):
        return HttpResponse(status=401)
    if len(request.body) > 16_384:
        return HttpResponse(status=413)
    try:
        payload = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return HttpResponse(status=400)
    if (
        not isinstance(payload, dict)
        or payload.get("RecordType") != "Bounce"
        or not isinstance(payload.get("Email"), str)
    ):
        return HttpResponse(status=400)
    if payload.get("TypeCode") != 1 and payload.get("Inactive") is not True:
        return HttpResponse(status=204)
    addresses = list(
        NotificationAddress.objects.filter(
            email__iexact=payload["Email"]
        ).select_related("user")
    )
    if not addresses:
        return HttpResponse(status=204)
    reason = str(payload.get("Type") or "bounced")[:200]
    timestamp = timezone.now()
    with transaction.atomic():
        NotificationAddress.objects.filter(
            pk__in=[item.pk for item in addresses]
        ).update(bounced_at=timestamp, bounce_reason=reason, updated_at=timestamp)
        for item in addresses:
            _setting(item.user, "notifications.email_enabled", False, ValueType.BOOL)
    return HttpResponse(status=204)
