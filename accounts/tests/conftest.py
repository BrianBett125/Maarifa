"""Keep login-throttle state isolated from local Redis and neighboring tests."""

import pytest
from django.test import override_settings


@pytest.fixture(autouse=True)
def isolated_account_cache():
    """Use an in-memory cache so auth tests cannot leave lockouts behind."""
    with override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": "maarifa-account-tests",
            }
        }
    ):
        yield
