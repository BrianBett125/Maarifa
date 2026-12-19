"""Shared constants and errors for the versioned portability formats."""

FORMAT_VERSION = 1
MAX_TEXT_BYTES = 2 * 1024 * 1024


class ImportFormatError(ValueError):
    """Uploaded data is unsupported, malformed, or unsafe to import."""
