"""Define URL patterns for for accounts."""

from django.contrib.auth import views as auth_views
from django.urls import path, include
from . import views

app_name = 'accounts'
urlpatterns= [
        # The default LoginView leaves an already-signed-in user on the login
        # form, the same inconsistency the register view used to have. Override
        # it here so both auth-entry pages redirect a user who is already in;
        # this path must come before the include so it wins the name lookup.
        path(
            'login/',
            auth_views.LoginView.as_view(redirect_authenticated_user=True),
            name='login',
        ),
        # include default auth urls (logout, password change/reset, ...)
        path('', include('django.contrib.auth.urls')),
        # registration page
        path('register/', views.register, name='register'),
]
