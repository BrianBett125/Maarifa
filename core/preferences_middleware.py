"""Apply each request's language and time zone for the duration of rendering."""

from django.utils import timezone, translation

from .preferences import preferences_for


class PreferencesMiddleware:
    """Expose validated preferences and activate their locale/time zone."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        preferences = preferences_for(getattr(request, 'user', None))
        request.ui_preferences = preferences
        translation.activate(preferences['language'])
        timezone.activate(preferences['timezone'])
        try:
            response = self.get_response(request)
        finally:
            translation.deactivate()
            timezone.deactivate()
        response['Content-Language'] = preferences['language']
        return response
