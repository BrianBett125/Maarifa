"""Validated user interface preferences read from the shared settings engine."""

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.utils.translation import gettext_lazy as _

from . import audit
from .config import settings

PREFERENCE_DEFAULTS = {
    'ui.theme': 'system',
    'ui.language': 'en',
    'ui.timezone': 'UTC',
    'ui.density': 'comfortable',
    'ui.data_light': False,
}
THEME_CHOICES = (('system', 'System'), ('light', 'Light'), ('dark', 'Dark'))
LANGUAGE_CHOICES = (('en', _('English')), ('sw', _('Kiswahili')))
DENSITY_CHOICES = (('comfortable', 'Comfortable'), ('compact', 'Compact'))


def preferences_for(user=None):
    """Return safe preferences, resolved with one batched cache/database read."""
    scope = user if getattr(user, 'is_authenticated', False) else None
    values = settings.get_many(
        PREFERENCE_DEFAULTS,
        scope=scope,
        defaults=PREFERENCE_DEFAULTS,
    )
    result = {
        'theme': values['ui.theme'],
        'language': values['ui.language'],
        'timezone': values['ui.timezone'],
        'density': values['ui.density'],
        'data_light': values['ui.data_light'] in (True, 'True', 'true', '1', 'on'),
    }
    valid = {
        'theme': {value for value, _ in THEME_CHOICES},
        'language': {value for value, _ in LANGUAGE_CHOICES},
        'density': {value for value, _ in DENSITY_CHOICES},
    }
    for name, choices in valid.items():
        if result[name] not in choices:
            _audit_invalid(name, result[name], user)
            result[name] = PREFERENCE_DEFAULTS[f'ui.{name}']
    try:
        ZoneInfo(result['timezone'])
    except (TypeError, ValueError, ZoneInfoNotFoundError):
        _audit_invalid('timezone', result['timezone'], user)
        result['timezone'] = PREFERENCE_DEFAULTS['ui.timezone']
    return result


def _audit_invalid(name, value, user):
    """Record invalid non-secret preference data without logging its value."""
    audit.emit(
        'setting.read.invalid',
        key=f'ui.{name}',
        scope=f'user:{user.pk}' if getattr(user, 'is_authenticated', False) else 'global',
        error=f'unsupported preference value ({type(value).__name__})',
    )
