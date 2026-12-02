"""Pytest bootstrap for the Maarifa project.

``ll_project.settings`` raises ``ImproperlyConfigured`` when
``DJANGO_SECRET_KEY`` is missing, and loads a local ``.env`` when present.
Tests must not depend on a developer's ``.env``, so a deterministic throwaway
key is provided only when the environment has none. This module is imported
before pytest-django configures Django, so the fallback is in place by the time
settings are read.
"""

import os

os.environ.setdefault('DJANGO_SECRET_KEY', 'django-insecure-test-only-key')

# A fixed, well-formed Fernet key so secret-Setting tests are deterministic and
# never touch a developer's real key. Like the secret key above, this is only a
# fallback: an exported value wins, and ``load_dotenv`` does not override what is
# already in the environment.
os.environ.setdefault(
    'SETTINGS_ENCRYPTION_KEY', 'aGcmAI1nQM9RczIOB2jVt2nqf3OFfIRQHCZlSkyhst0='
)
