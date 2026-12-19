"""Focused policy tests for G5.4 OAuth account safety."""
from types import SimpleNamespace

import pytest
from django.core.exceptions import ValidationError
from django.contrib.auth.models import User
from django.test import Client
from django.test import RequestFactory
from django.urls import reverse
from unittest.mock import patch

from accounts.adapters import MaarifaSocialAccountAdapter


def test_unverified_provider_email_cannot_authenticate_by_email():
    adapter = MaarifaSocialAccountAdapter()
    login = SimpleNamespace(provider=SimpleNamespace(id="google"))
    with patch.object(adapter, "is_email_verified", return_value=False):
        assert not adapter.can_authenticate_by_email(login, "person@example.com")


def test_only_google_and_github_can_authenticate_by_email():
    adapter = MaarifaSocialAccountAdapter()
    login = SimpleNamespace(provider=SimpleNamespace(id="other"))
    with patch.object(adapter, "is_email_verified", return_value=True):
        assert not adapter.can_authenticate_by_email(login, "person@example.com")


def test_verified_google_email_can_authenticate_by_email():
    adapter = MaarifaSocialAccountAdapter()
    login = SimpleNamespace(provider=SimpleNamespace(id="google"))
    with patch.object(adapter, "is_email_verified", return_value=True):
        assert adapter.can_authenticate_by_email(login, "person@example.com")


def test_explicit_link_requires_verified_matching_user_email():
    from allauth.core.exceptions import ImmediateHttpResponse

    adapter = MaarifaSocialAccountAdapter()
    request = RequestFactory().get("/accounts/security/")
    request.user = SimpleNamespace(is_authenticated=True, email="owner@example.com")
    sociallogin = SimpleNamespace(
        state={"process": "connect"},
        email_addresses=[SimpleNamespace(email="attacker@example.com", verified=True)],
    )
    with patch("accounts.adapters.feature_enabled", return_value=True):
        with pytest.raises(ImmediateHttpResponse):
            adapter.pre_social_login(request, sociallogin)


def test_required_mfa_role_is_redirected_until_mfa_is_completed():
    from accounts.middleware import SecurityFeatureMiddleware

    user = SimpleNamespace(is_authenticated=True, is_staff=False, is_superuser=False)
    request = RequestFactory().get("/learning/entries/")
    request.user = user
    request.session = {}
    def get_response(request):
        return None
    middleware = SecurityFeatureMiddleware(get_response)
    with (
        patch("accounts.middleware.feature_enabled", return_value=True),
        patch("accounts.middleware.has_role", return_value=True),
        patch("accounts.middleware.is_mfa_enabled", return_value=False),
        patch("accounts.middleware.config_settings.get", return_value=["moderator"]),
    ):
        response = middleware(request)
    assert response.status_code == 302
    assert response.url.startswith("/accounts/2fa/totp/activate/")


def test_disconnect_blocks_the_only_login_method():
    adapter = MaarifaSocialAccountAdapter()
    account = SimpleNamespace(user=SimpleNamespace(has_usable_password=lambda: False))
    with pytest.raises(ValidationError, match="another connected account"):
        adapter.validate_disconnect(account, [account])


def test_disconnect_allows_removal_when_password_login_exists():
    adapter = MaarifaSocialAccountAdapter()
    account = SimpleNamespace(user=SimpleNamespace(has_usable_password=lambda: True))
    adapter.validate_disconnect(account, [account])


@pytest.mark.django_db
def test_session_revoke_ends_another_session_immediately():
    user = User.objects.create_user(username="sessions", password="test-password-123")
    current = Client()
    current.force_login(user)
    current.get(reverse("accounts:sessions"))

    other = Client()
    other.force_login(user)
    other.get(reverse("accounts:sessions"))

    from allauth.usersessions.models import UserSession

    target = UserSession.objects.exclude(session_key=current.session.session_key).get(
        user=user
    )
    target_store = target._session_store()
    target_key = target.session_key
    response = current.post(
        reverse("accounts:session_revoke", args=[target.pk])
    )

    assert response.status_code == 302
    assert not target_store.exists(target_key)
    assert not UserSession.objects.filter(pk=target.pk).exists()


@pytest.mark.django_db
def test_totp_code_is_accepted_once():
    from allauth.mfa.models import Authenticator
    from allauth.mfa.totp.internal.auth import (
        TOTP,
        format_hotp_value,
        hotp_value,
        yield_hotp_counters_from_time,
    )

    user = User.objects.create_user(username="totp", password="test-password-123")
    secret = "JBSWY3DPEHPK3PXP"
    authenticator = TOTP.activate(user, secret)
    code = format_hotp_value(hotp_value(secret, next(yield_hotp_counters_from_time())))

    assert authenticator.validate_code(code)
    assert not authenticator.validate_code(code)
    assert Authenticator.objects.filter(user=user, type=Authenticator.Type.TOTP).exists()


@pytest.mark.django_db
def test_recovery_code_is_single_use():
    from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes

    user = User.objects.create_user(username="recovery", password="test-password-123")
    recovery = RecoveryCodes.activate(user)
    code = recovery.generate_codes()[0]

    assert recovery.validate_code(code)
    assert not recovery.validate_code(code)
