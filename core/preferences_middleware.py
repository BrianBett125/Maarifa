"""Apply each request's language and time zone for the duration of rendering."""

from django.utils import timezone, translation
from django.conf import settings

from .preferences import LANGUAGE_CHOICES, preferences_for
from .config import feature_enabled, settings as config_settings


class PreferencesMiddleware:
    """Expose validated preferences and activate their locale/time zone."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        preferences = preferences_for(getattr(request, 'user', None))
        user = getattr(request, 'user', None)
        if not getattr(user, 'is_authenticated', False):
            cookie_language = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
            if cookie_language in {code for code, _label in LANGUAGE_CHOICES}:
                preferences['language'] = cookie_language
        request.ui_preferences = preferences
        request.LANGUAGE_CODE = preferences['language']
        request.offline_enabled = bool(
            getattr(request, 'user', None) and request.user.is_authenticated
            and feature_enabled('pwa', user=request.user)
            and feature_enabled('offline_mode', user=request.user)
        )
        request.pwa_offline_entries = config_settings.get('pwa.offline_entries', default=20)
        translation.activate(preferences['language'])
        timezone.activate(preferences['timezone'])
        try:
            response = self.get_response(request)
        finally:
            translation.deactivate()
            timezone.deactivate()
        response['Content-Language'] = preferences['language']
        return response
