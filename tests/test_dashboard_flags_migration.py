"""Verify dashboard feature flags are database-backed and enabled by migration."""

import pytest
from django.urls import reverse

from core.config import feature_enabled
from core.models import FeatureFlag

pytestmark = pytest.mark.django_db


def test_dashboard_flags_are_enabled_in_db_and_remain_toggleable(client, django_user_model):
    user = django_user_model.objects.create_user(
        username='dash-flag-check', password='strong-password-1'
    )
    for key in ('dashboard', 'progress_charts', 'streaks', 'goals'):
        flag = FeatureFlag.objects.get(key=key)
        assert flag.enabled is True
        assert feature_enabled(key, user=user) is True

    client.force_login(user)
    response = client.get(reverse('dashboard:dashboard'))
    assert response.status_code == 200
    assert b'href="/dashboard/"' in response.content

    # Remains fully database-dynamic: turning the DB row off hides it again.
    FeatureFlag.objects.filter(key='dashboard').update(enabled=False)
    from django.core.cache import cache

    cache.clear()
    assert client.get(reverse('dashboard:dashboard')).status_code == 404
