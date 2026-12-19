"""Learner-facing settings routes owned by the core configuration app."""

from django.urls import path

from . import preference_views

app_name = 'core'

urlpatterns = [
    path('settings/', preference_views.settings_page, name='settings'),
    path('settings/theme/', preference_views.set_theme, name='set_theme'),
    path('language/', preference_views.set_language, name='set_language'),
]
