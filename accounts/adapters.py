"""Allauth policy hooks for Maarifa's existing account and audit contracts."""

import time

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from allauth.account.adapter import DefaultAccountAdapter
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.providers.base import AuthProcess

from core.audit import record
from core.config import feature_enabled, settings as config_settings
from core.rbac import assign_owner_role


class MaarifaAccountAdapter(DefaultAccountAdapter):
    """Preserve role seeding and identifier lockout on allauth sign-up/login."""

    def save_user(self, request, user, form, commit=True):
        user = super().save_user(request, user, form, commit=commit)
        if commit:
            assign_owner_role(user)
        return user

    @staticmethod
    def _login_keys(credentials):
        import hashlib

        identifier = str(
            credentials.get("username") or credentials.get("email") or ""
        ).strip().casefold()
        identity = hashlib.sha256(identifier.encode()).hexdigest()[:24]
        return f"auth:login:failed:{identity}", f"auth:login:locked:{identity}"

    def pre_authenticate(self, request, **credentials):
        _counter_key, lock_key = self._login_keys(credentials)
        locked_until = cache.get(lock_key)
        if locked_until and float(locked_until) > time.time():
            retry = max(1, int(float(locked_until) - time.time()))
            response = HttpResponse(
                _("Sign-in is temporarily locked after repeated failures."),
                status=429,
            )
            response["Retry-After"] = str(retry)
            raise ImmediateHttpResponse(response)
        return super().pre_authenticate(request, **credentials)

    def authentication_failed(self, request, **credentials):
        counter_key, lock_key = self._login_keys(credentials)
        limit = max(
            1, int(config_settings.get("auth.login_attempts_per_min", default=10))
        )
        lockout_minutes = max(
            1, int(config_settings.get("auth.lockout_minutes", default=15))
        )
        if cache.add(counter_key, 1, timeout=70):
            count = 1
        else:
            count = cache.incr(counter_key)
        if count >= limit:
            cache.set(lock_key, time.time() + lockout_minutes * 60, timeout=lockout_minutes * 60)
            record(
                action="auth.login.lockout",
                target="login",
                after={"attempts": count, "lockout_minutes": lockout_minutes},
            )
        else:
            record(
                action="auth.login.failure", target="login", after={"attempts": count}
            )

    def authenticate(self, request, **credentials):
        user = super().authenticate(request, **credentials)
        if user:
            counter_key, _ = self._login_keys(credentials)
            cache.delete(counter_key)
        return user


class MaarifaSocialAccountAdapter(DefaultSocialAccountAdapter):
    """Require trusted, verified provider email and explicit account linking."""

    providers = {"google", "github"}

    def validate_disconnect(self, account, accounts):
        """Never allow removing the account's only usable sign-in method."""
        if len(accounts) <= 1 and not account.user.has_usable_password():
            raise ValidationError(
                _("Add a password or another connected account before disconnecting this one.")
            )

    def can_authenticate_by_email(self, login, email):
        provider = login.provider
        return (
            provider.id in self.providers
            and self.is_email_verified(provider, email)
        )

    def pre_social_login(self, request, sociallogin):
        if not feature_enabled("oauth"):
            raise ImmediateHttpResponse(
                HttpResponseRedirect(reverse("accounts:login"))
            )

        if sociallogin.state.get("process") == AuthProcess.CONNECT:
            user = request.user
            verified_emails = {
                address.email.casefold()
                for address in sociallogin.email_addresses
                if address.verified
            }
            existing_email = getattr(user, "email", "").strip().casefold()
            if (
                not user.is_authenticated
                or not existing_email
                or existing_email not in verified_emails
            ):
                raise ImmediateHttpResponse(
                    HttpResponseRedirect(reverse("accounts:security"))
                )

    def is_open_for_signup(self, request, sociallogin):
        return feature_enabled("oauth") and super().is_open_for_signup(
            request, sociallogin
        )


def oauth_providers_enabled():
    if not feature_enabled("oauth"):
        return []
    available = []
    labels = {"google": "Google", "github": "GitHub"}
    for provider in ("google", "github"):
        config = settings.SOCIALACCOUNT_PROVIDERS.get(provider, {})
        if config.get("APPS"):
            available.append({"id": provider, "name": labels[provider]})
    return available


def oauth_provider_configured(provider):
    return any(item["id"] == provider for item in oauth_providers_enabled())
