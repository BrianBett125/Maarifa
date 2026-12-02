"""Pytest bootstrap for the Maarifa project.

Deliberately sets no environment variables. ``ll_project.settings`` reads its
configuration at import time, and pytest-django imports that module from its
``pytest_load_initial_conftests`` hook, which runs *before* the root conftest is
loaded. An ``os.environ.setdefault`` here would therefore land after settings
were already built and would silently do nothing -- which is exactly the bug that
left CI red while local runs (which have a ``.env``) passed.

The test environment is supplied from outside this file:

* locally, a ``.env`` file, loaded by ``load_dotenv`` inside settings;
* in CI, the ``env:`` block of ``.github/workflows/ci.yml``.

Both must define ``DJANGO_SECRET_KEY`` and ``SETTINGS_ENCRYPTION_KEY`` (the two
settings with no usable in-code default) alongside ``DATABASE_URL`` and
``REDIS_URL``.
"""
