"""Define URL patterns for for accounts."""

from django.urls import path, include
from allauth.account import views as account_views
from allauth.usersessions.views import list_usersessions
from . import views

app_name = "accounts"
urlpatterns = [
    # The default LoginView leaves an already-signed-in user on the login
    # form, the same inconsistency the register view used to have. Override
    # it here so both auth-entry pages redirect a user who is already in;
    # this path must come before the include so it wins the name lookup.
    path(
        "login/",
        account_views.login,
        name="login",
    ),
    path("register/", account_views.signup, name="register"),
    path("logout/", views.logout, name="logout"),
    path("security/", views.security_settings, name="security"),
    path("sessions/", list_usersessions, name="sessions"),
    path(
        "sessions/<int:session_id>/revoke/",
        views.session_revoke,
        name="session_revoke",
    ),
    # Keep the existing password change/reset URL contract while allauth owns
    # password/social login, MFA, connected accounts and session management.
    path("", include("django.contrib.auth.urls")),
]
