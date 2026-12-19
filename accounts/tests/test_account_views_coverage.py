"""Exercise the account views' registration and security policy branches."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.http import HttpResponse
from django.test import RequestFactory
from django.urls import reverse

from accounts import views


@pytest.mark.django_db
def test_register_get_and_authenticated_redirect():
    factory = RequestFactory()
    request = factory.get("/accounts/register/")
    request.user = AnonymousUser()
    response = views.register(request)
    assert response.status_code == 200

    request.user = SimpleNamespace(is_authenticated=True)
    response = views.register(request)
    assert response.status_code == 302
    assert response.url == reverse("learning_logs:index")


def test_register_invalid_post_renders_form():
    request = RequestFactory().post("/accounts/register/", {"username": "x"})
    request.user = AnonymousUser()
    with patch.object(views, "UserCreationForm") as form_class:
        form = form_class.return_value
        form.is_valid.return_value = False
        with patch.object(views, "render", return_value=Mock(status_code=200)) as render:
            response = views.register(request)
    assert response.status_code == 200
    assert render.call_args.args[2]["form"] is form


@pytest.mark.django_db
def test_register_valid_post_assigns_owner_and_logs_in():
    user = User(username="new-user")
    request = RequestFactory().post("/accounts/register/", {"username": "new-user"})
    request.user = AnonymousUser()
    with (
        patch.object(views, "UserCreationForm") as form_class,
        patch.object(views, "assign_owner_role") as assign_owner,
        patch.object(views, "login") as login,
    ):
        form = form_class.return_value
        form.is_valid.return_value = True
        form.save.return_value = user
        response = views.register(request)
    assign_owner.assert_called_once_with(user)
    login.assert_called_once_with(request, user)
    assert response.status_code == 302


@pytest.mark.django_db
def test_security_settings_handles_required_staff_role(client, django_user_model):
    user = django_user_model.objects.create_user(username="staff-security", password="pass")
    user.is_staff = True
    user.save(update_fields=["is_staff"])
    client.force_login(user)
    with (
        patch("accounts.views.config_settings.get", return_value=["staff"]),
        patch("accounts.views.feature_enabled", side_effect=[True, False]),
        patch("accounts.views.has_role", return_value=False),
        patch("allauth.mfa.utils.is_mfa_enabled", return_value=True),
    ):
        response = client.get(reverse("accounts:security"))
    assert response.status_code == 200
    assert response.context["mfa_required"] is True
    assert response.context["oauth_enabled"] is True
    assert response.context["mfa_enabled"] is False


@pytest.mark.django_db
def test_security_settings_handles_non_string_role_configuration(client, django_user_model):
    user = django_user_model.objects.create_user(username="role-security", password="pass")
    client.force_login(user)
    with (
        patch("accounts.views.config_settings.get", return_value="moderator"),
        patch("accounts.views.feature_enabled", return_value=False),
        patch("allauth.mfa.utils.is_mfa_enabled", return_value=False),
    ):
        response = client.get(reverse("accounts:security"))
    assert response.status_code == 200
    assert response.context["mfa_required"] is False


@pytest.mark.django_db
def test_session_revoke_returns_404_for_missing_and_current_sessions(client, django_user_model):
    user = django_user_model.objects.create_user(username="revoke-cases", password="pass")
    client.force_login(user)
    client.get(reverse("accounts:sessions"))
    with patch("allauth.usersessions.models.UserSession.objects.filter") as filter_sessions:
        filter_sessions.return_value.first.return_value = None
        response = client.post(reverse("accounts:session_revoke", args=[12345]))
    assert response.status_code == 404

    session = Mock()
    session.is_current.return_value = True
    with patch("allauth.usersessions.models.UserSession.objects.filter") as filter_sessions:
        filter_sessions.return_value.first.return_value = session
        response = client.post(reverse("accounts:session_revoke", args=[12345]))
    assert response.status_code == 404
    session.end.assert_not_called()


def test_throttled_login_keys_hash_identifier_and_rounds_to_minute():
    request = RequestFactory().post("/accounts/login/", {"username": " User@Example.com "})
    with patch("django.utils.timezone.now") as now:
        now.return_value.timestamp.return_value = 121
        counter, lock = views.ThrottledLoginView()._keys(request)
    assert counter.startswith("auth:login:failed:")
    assert counter.endswith(":2")
    assert lock.startswith("auth:login:locked:")
    assert "user@example.com" not in counter + lock


def test_throttled_login_locked_response_sets_retry_after():
    request = RequestFactory().post("/accounts/login/", {"username": "locked"})
    view = views.ThrottledLoginView()
    view.setup(request)
    response = HttpResponse(status=429)
    with (
        patch("django.core.cache.cache.get", return_value=1200),
        patch("django.utils.timezone.now") as now,
        patch("django.shortcuts.render", return_value=response) as render,
    ):
        now.return_value.timestamp.return_value = 1100
        result = view.post(request)
    assert result["Retry-After"] == "100"
    assert render.call_args.kwargs["status"] == 429


def test_throttled_login_unlocked_uses_configured_limits():
    request = RequestFactory().post("/accounts/login/", {"username": "user"})
    view = views.ThrottledLoginView()
    view.setup(request)
    expected = Mock()
    with (
        patch("django.core.cache.cache.get", return_value=None),
        patch("core.config.settings.get", side_effect=[0, -2]),
        patch("django.contrib.auth.views.LoginView.post", return_value=expected),
    ):
        result = view.post(request)
    assert result is expected
    assert view._login_limit == 1
    assert view._lockout_minutes == 1


def test_throttled_login_failed_attempt_records_and_locks_at_limit():
    view = views.ThrottledLoginView()
    view._login_counter_key = "counter"
    view._login_lock_key = "lock"
    view._login_limit = 2
    view._lockout_minutes = 3
    form = Mock()
    expected = Mock()
    with (
        patch("django.core.cache.cache.add", return_value=False),
        patch("django.core.cache.cache.incr", return_value=2),
        patch("django.core.cache.cache.set") as cache_set,
        patch("core.audit.record") as record,
        patch("django.utils.timezone.now") as now,
        patch("django.contrib.auth.views.LoginView.form_invalid", return_value=expected),
    ):
        now.return_value.timestamp.return_value = 100
        result = view.form_invalid(form)
    assert result is expected
    cache_set.assert_called_once_with("lock", 280, timeout=180)
    record.assert_called_once_with(
        action="auth.login.lockout",
        target="login",
        after={"attempts": 2, "lockout_minutes": 3},
    )


def test_throttled_login_first_failed_attempt_records_without_lockout():
    view = views.ThrottledLoginView()
    view._login_counter_key = "counter"
    view._login_lock_key = "lock"
    view._login_limit = 2
    view._lockout_minutes = 3
    with (
        patch("django.core.cache.cache.add", return_value=True),
        patch("django.core.cache.cache.set") as cache_set,
        patch("core.audit.record") as record,
        patch("django.contrib.auth.views.LoginView.form_invalid", return_value="invalid"),
    ):
        result = view.form_invalid(Mock())
    assert result == "invalid"
    cache_set.assert_not_called()
    record.assert_called_once_with(
        action="auth.login.failure", target="login", after={"attempts": 1}
    )


def test_throttled_login_success_clears_failure_counter():
    view = views.ThrottledLoginView()
    view._login_counter_key = "counter"
    form = Mock()
    with (
        patch("django.core.cache.cache.delete") as cache_delete,
        patch("django.contrib.auth.views.LoginView.form_valid", return_value="ok"),
    ):
        result = view.form_valid(form)
    assert result == "ok"
    cache_delete.assert_called_once_with("counter")
