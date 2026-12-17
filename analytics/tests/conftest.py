import pytest
from django.core.cache import cache
from django.contrib.auth.models import User

from core.rbac import assign_owner_role


@pytest.fixture
def user(db):
    account = User.objects.create_user(username='analytics-owner', password='pass-12345')
    assign_owner_role(account)
    return account


@pytest.fixture(autouse=True)
def isolate_settings_cache():
    """Avoid stale user-scoped settings after test transactions roll back."""
    cache.clear()
    yield
    cache.clear()
