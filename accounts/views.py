from django.shortcuts import render, redirect
from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.contrib.auth.forms import UserCreationForm
from django.db import transaction

from core.rbac import assign_owner_role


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
