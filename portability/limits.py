from core.config import settings

MAX_ARCHIVE_RATIO = 100
DEFAULT_EXPORT_FORMATS = ('json', 'markdown', 'pdf')
DEFAULT_EXPORT_MAX_MB = 200
DEFAULT_EXPORT_LINK_TTL_MINUTES = 30
DEFAULT_IMPORT_MAX_MB = 100
DEFAULT_IMPORT_MAX_ENTRIES = 20000
MAX_ARCHIVE_RATIO = 100


def export_formats(user=None):
    value = settings.get('exports.formats', scope=user, default=list(DEFAULT_EXPORT_FORMATS))
    if not isinstance(value, (list, tuple)):
        return DEFAULT_EXPORT_FORMATS
    allowed = tuple(item for item in value if item in DEFAULT_EXPORT_FORMATS)
    return allowed


def export_max_bytes(user=None):
    return max(1, int(settings.get('exports.max_mb', scope=user, default=DEFAULT_EXPORT_MAX_MB))) * 1024 * 1024


def import_max_bytes(user=None):
    return max(1, int(settings.get('imports.max_mb', scope=user, default=DEFAULT_IMPORT_MAX_MB))) * 1024 * 1024


def import_max_entries(user=None):
    return max(1, int(settings.get('imports.max_entries', scope=user, default=DEFAULT_IMPORT_MAX_ENTRIES)))


def link_ttl_seconds(user=None):
    minutes = max(1, int(settings.get('exports.link_ttl_minutes', scope=user, default=DEFAULT_EXPORT_LINK_TTL_MINUTES)))
    return minutes * 60
