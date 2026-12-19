from datetime import timedelta
from uuid import UUID, uuid4
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from core.config import feature_enabled, has
from .authentication import issue_token
from .models import ApiToken


@login_required
@require_http_methods(["GET", "POST"])
def tokens(request):
    if not feature_enabled("rest_api", user=request.user):
        raise Http404
    if not has(request.user, "api.token.create"):
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied
    issued = None
    error = None
    creation_key = str(uuid4())
    if request.method == "POST":
        name = request.POST.get("name", "").strip()[:120]
        scopes = request.POST.get("scopes", "read")
        expires_days = request.POST.get("expires_days", "").strip()
        try:
            if not name or scopes not in ("read", "write"):
                raise ValueError("Enter a name and valid scope.")
            expires = (
                timezone.now() + timedelta(days=int(expires_days))
                if expires_days
                else None
            )
            if expires and int(expires_days) < 1:
                raise ValueError("Expiry must be at least one day.")
            submitted_key = UUID(request.POST.get("creation_key", ""))
            raw, digest, prefix = issue_token()
            token, created = ApiToken.objects.get_or_create(
                user=request.user,
                creation_key=submitted_key,
                defaults={
                    "name": name,
                    "scopes": scopes,
                    "key_hash": digest,
                    "prefix": prefix,
                    "expires_at": expires,
                },
            )
            if created:
                issued = raw
            else:
                error = (
                    "This token request was already used. Create a new token if needed."
                )
        except (ValueError, TypeError):
            error = "Enter a name, a valid scope, and a positive expiry in days."
    return render(
        request,
        "api/tokens.html",
        {
            "tokens": ApiToken.objects.filter(user=request.user),
            "issued_token": issued,
            "error": error,
            "creation_key": creation_key,
        },
    )


@login_required
@require_http_methods(["POST"])
def revoke_token(request, token_id):
    if not feature_enabled("rest_api", user=request.user):
        raise Http404
    if not has(request.user, "api.token.create"):
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied
    token = get_object_or_404(ApiToken, pk=token_id, user=request.user)
    token.revoked_at = timezone.now()
    token.save(update_fields=["revoked_at"])
    return redirect("api-tokens")
