import pytest
from django.contrib.auth.models import User
from django.core.cache.backends.locmem import LocMemCache
from django.utils import timezone

from core.models import FeatureFlag
from services.llm.models import AIConsent


@pytest.fixture
def llm_cache(monkeypatch):
    cache = LocMemCache('llm-test', {})
    cache.clear()
    monkeypatch.setattr('core.config.cache', cache)
    monkeypatch.setattr('core.models.cache', cache)
    monkeypatch.setattr('services.llm.gateway.cache', cache)
    monkeypatch.setattr('services.llm.tasks.cache', cache)
    monkeypatch.setattr('services.llm.views.cache', cache)
    return cache


@pytest.fixture
def user(db, llm_cache):
    return User.objects.create_user(username='llm-owner', password='test-password-123')


@pytest.fixture
def other_user(db, llm_cache):
    return User.objects.create_user(username='llm-other', password='test-password-123')


@pytest.fixture
def ai_enabled(db, llm_cache):
    flag, _ = FeatureFlag.objects.update_or_create(
        key='ai', defaults={'enabled': True, 'rollout': {}},
    )
    return flag


@pytest.fixture
def consented(user):
    return AIConsent.objects.create(user=user, accepted_at=timezone.now())
