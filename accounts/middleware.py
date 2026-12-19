"""Dark-launch gates and role-based MFA enforcement for G5.4."""

from urllib.parse import urlencode

from django.http import HttpResponseNotFound
from django.shortcuts import redirect
from django.urls import reverse

from allauth.mfa.models import Authenticator
from allauth.mfa.utils import is_mfa_enabled
from allauth.account.authentication import get_authentication_records

from core.config import feature_enabled, has_role, settings as config_settings
from .adapters import oauth_provider_configured


class SecurityFeatureMiddleware:
    """Honor OAuth/MFA rollout flags and require MFA for configured roles."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        if path.startswith("/accounts/google/") or path.startswith("/accounts/github/"):
            provider = path.split("/", 3)[2]
            if not oauth_provider_configured(provider):
                return HttpResponseNotFound("OAuth sign-in is not enabled.")

        if not feature_enabled("mfa") and path in {
            "/accounts/2fa/totp/activate/",
            "/accounts/2fa/recovery-codes/generate/",
        }:
            return HttpResponseNotFound("MFA setup is not enabled.")

        user = getattr(request, "user", None)
        if user and user.is_authenticated and feature_enabled("mfa"):
            required_roles = config_settings.get(
                "mfa.required_roles", default=["moderator"]
            )
            if isinstance(required_roles, (list, tuple)) and any(
                _has_required_role(user, role) for role in required_roles
            ):
                if not is_mfa_enabled(user, [Authenticator.Type.TOTP]):
                    if not _allowed_before_mfa(path):
                        return redirect("mfa_activate_totp")
                else:
                    authenticated_with_mfa = any(
                        record.get("method") == "mfa"
                        for record in get_authentication_records(request, user)
                    )
                    if not authenticated_with_mfa:
                        if not _allowed_for_mfa_reauthentication(path):
                            target = reverse("mfa_reauthenticate")
                            query = urlencode({"next": request.get_full_path()})
                            return redirect(f"{target}?{query}")

        return self.get_response(request)


def _has_required_role(user, role):
    if not isinstance(role, str):
        return False
    if role == "staff":
        return bool(user.is_staff or user.is_superuser)
    return has_role(user, role)


def _allowed_before_mfa(path):
    return path in {
        "/accounts/2fa/totp/activate/",
        "/accounts/2fa/reauthenticate/",
        "/accounts/2fa/authenticate/",
        "/accounts/security/",
        "/accounts/logout/",
    }


def _allowed_for_mfa_reauthentication(path):
    return path in {
        "/accounts/2fa/reauthenticate/",
        "/accounts/2fa/authenticate/",
        "/accounts/2fa/totp/deactivate/",
        "/accounts/2fa/recovery-codes/",
        "/accounts/2fa/recovery-codes/generate/",
        "/accounts/2fa/recovery-codes/download/",
        "/accounts/security/",
        "/accounts/logout/",
    }
