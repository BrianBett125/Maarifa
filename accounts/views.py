from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.contrib.auth.forms import UserCreationForm
from django.db import transaction
from django.views.decorators.http import require_POST

from core.rbac import assign_owner_role
from core.config import feature_enabled, has_role, settings as config_settings


def register(request):
    """Register a new user.

    An already-authenticated user has no use for the registration form. The
    navbar correctly shows the signed-in state (``user.is_authenticated`` in
    ``base.html``), but without this guard a logged-in user who follows a stale
    "Register" link -- or revisits ``/accounts/register/`` -- would see the
    form with no way to know they are already signed in. Redirecting them to
    the post-login landing keeps the auth state consistent across the UI.
    """
    if request.user.is_authenticated:
        return redirect("learning_logs:index")
    if request.method != "POST":
        # Display blank registration form.
        form = UserCreationForm()
    else:
        # Process completed form.
        form = UserCreationForm(data=request.POST)
        if form.is_valid():
            with transaction.atomic():
                new_user = form.save()
                assign_owner_role(new_user)
            # Log the user in and then redirect to home page.
            login(request, new_user)
            return redirect("learning_logs:index")

    # Display a blank or invalid form.
    context = {"form": form}
    return render(request, "registration/register.html", context)


@require_POST
def logout(request):
    """Keep sign-out CSRF protected and unavailable to cross-site GETs."""
    from allauth.account.views import logout as allauth_logout

    return allauth_logout(request)


class ThrottledLoginView(LoginView):
    """Apply a configurable per-identifier failed-login limit and audit lockouts."""

    def _keys(self, request):
        from django.utils import timezone
        import hashlib

        identifier = request.POST.get("username", "").strip().casefold()
        identity = hashlib.sha256(identifier.encode()).hexdigest()[:24]
        minute = int(timezone.now().timestamp() // 60)
        return f"auth:login:failed:{identity}:{minute}", f"auth:login:locked:{identity}"

    def post(self, request, *args, **kwargs):
        from django.core.cache import cache
        from django.shortcuts import render
        from core.config import settings as app_settings

        counter_key, lock_key = self._keys(request)
        locked_until = cache.get(lock_key)
        if locked_until:
            from django.utils import timezone

            retry = max(1, int(float(locked_until) - timezone.now().timestamp()))
            response = render(
                request, "api/429.html", {"retry_after": retry}, status=429
            )
            response["Retry-After"] = str(retry)
            return response
        self._login_counter_key = counter_key
        self._login_lock_key = lock_key
        self._login_limit = max(
            1, int(app_settings.get("auth.login_attempts_per_min", default=10))
        )
        self._lockout_minutes = max(
            1, int(app_settings.get("auth.lockout_minutes", default=15))
        )
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        from django.core.cache import cache
        from core.audit import record

        key = getattr(self, "_login_counter_key", None)
        if key:
            if cache.add(key, 1, timeout=70):
                count = 1
            else:
                count = cache.incr(key)
            if count >= self._login_limit:
                from django.utils import timezone

                cache.set(
                    self._login_lock_key,
                    timezone.now().timestamp() + self._lockout_minutes * 60,
                    timeout=self._lockout_minutes * 60,
                )
                record(
                    action="auth.login.lockout",
                    target="login",
                    after={
                        "attempts": count,
                        "lockout_minutes": self._lockout_minutes,
                    },
                )
            else:
                record(
                    action="auth.login.failure",
                    target="login",
                    after={"attempts": count},
                )
        return super().form_invalid(form)

    def form_valid(self, form):
        from django.core.cache import cache

        key = getattr(self, "_login_counter_key", None)
        if key:
            cache.delete(key)
        return super().form_valid(form)


@login_required
def security_settings(request):
    """Show the current account's connected logins, MFA, and sessions."""
    from allauth.mfa.models import Authenticator
    from allauth.mfa.utils import is_mfa_enabled
    from allauth.socialaccount.models import SocialAccount

    required_roles = config_settings.get(
        "mfa.required_roles", default=["moderator"]
    )
    required = False
    if isinstance(required_roles, (list, tuple)):
        required = any(
            (role == "staff" and (request.user.is_staff or request.user.is_superuser))
            or (isinstance(role, str) and has_role(request.user, role))
            for role in required_roles
        )
    return render(
        request,
        "accounts/security.html",
        {
            "oauth_enabled": feature_enabled("oauth"),
            "mfa_enabled": feature_enabled("mfa"),
            "mfa_required": required,
            "totp_enabled": is_mfa_enabled(
                request.user, [Authenticator.Type.TOTP]
            ),
            "connected_accounts": SocialAccount.objects.filter(user=request.user),
        },
    )


@login_required
@require_POST
def session_revoke(request, session_id):
    """End one of the signed-in user's other sessions immediately."""
    from allauth.usersessions.models import UserSession
    session = UserSession.objects.filter(
        pk=session_id, user=request.user
    ).first()
    if session is None or session.is_current():
        from django.http import Http404

        raise Http404
    session.end()
    return redirect("accounts:sessions")
