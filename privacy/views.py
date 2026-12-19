from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.config import feature_enabled

from .forms import AccountDeletionForm
from .models import AccountDeletionRequest
from .services import (
    deletion_grace_days,
    inventory_for,
    reauthentication_error,
    schedule_account_deletion,
)


@login_required
def privacy_page(request):
    from allauth.mfa.models import Authenticator

    deletion = AccountDeletionRequest.objects.filter(user=request.user).first()
    return render(request, "privacy/privacy.html", {
        "inventory": inventory_for(request.user),
        "deletion": deletion,
        "deletion_is_cancellable": bool(
            deletion and deletion.scheduled_for > timezone.now()
        ),
        "deletion_form": AccountDeletionForm(),
        "exports_enabled": feature_enabled("exports", user=request.user),
        "grace_days": deletion_grace_days(),
        "has_totp": Authenticator.objects.filter(
            user=request.user, type=Authenticator.Type.TOTP
        ).exists(),
    })


@login_required
@require_POST
def delete_account_request(request):
    form = AccountDeletionForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("Check the account deletion confirmation fields."))
        return redirect("privacy:privacy")
    if form.cleaned_data["confirmation"] != "DELETE MY ACCOUNT":
        messages.error(request, _("Type DELETE MY ACCOUNT exactly to confirm."))
        return redirect("privacy:privacy")
    error = reauthentication_error(
        request.user,
        password=form.cleaned_data["password"],
        code=form.cleaned_data["code"],
        session_auth_at=request.session.get("privacy_recent_auth"),
    )
    if error:
        messages.error(request, _(error))
        return redirect("privacy:privacy")
    deletion, created = schedule_account_deletion(request.user)
    if created:
        messages.success(
            request,
            _("Account deletion is scheduled for %(date)s. Sign in again or cancel it before then to keep your account.")
            % {"date": timezone.localtime(deletion.scheduled_for).strftime("%Y-%m-%d %H:%M %Z")},
        )
    return redirect("privacy:privacy")


@login_required
@require_POST
def delete_account_cancel(request):
    from .services import cancel_account_deletion

    cancelled = cancel_account_deletion(request.user, reason="user")
    if cancelled:
        messages.success(request, _("Your account deletion request was cancelled."))
    return redirect("privacy:privacy")
