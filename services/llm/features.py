"""Runtime AI feature gates shared by UI, tasks, and the gateway."""

from core.config import feature_enabled, settings as app_settings

from .schemas import CAPABILITIES


def capability_enabled(user, capability, *, feature_flag=None):
    """Return whether the global switch, optional UI flag, and capability allow use."""
    if capability not in CAPABILITIES or not feature_enabled('ai', user=user):
        return False
    if feature_flag and not feature_enabled(feature_flag, user=user):
        return False
    allowed = app_settings.get('ai.enabled_capabilities', scope=user, default=list(CAPABILITIES))
    return isinstance(allowed, (list, tuple)) and capability in allowed
