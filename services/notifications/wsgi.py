"""Gunicorn entry point for the standalone notification sender."""

from .app import application  # noqa: F401 - imported as Gunicorn's WSGI target
