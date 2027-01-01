"""Verify Tier 2 feature flags are database-backed and enabled by migration."""

import importlib

import pytest
from django.core.cache import cache
from django.urls import reverse

from core.config import feature_enabled
from core.models import FeatureFlag

TIER2_FLAGS = importlib.import_module("core.migrations.0050_enable_tier2_flags").TIER2_FLAGS

pytestmark = pytest.mark.django_db


def test_tier2_flags_enabled_in_db_and_remain_toggleable(client, django_user_model):
    cache.clear()
    user = django_user_model.objects.create_user(
        username="tier2-flag-user", password="strong-password-1"
    )
    for key in TIER2_FLAGS:
        flag = FeatureFlag.objects.get(key=key)
        assert flag.enabled is True, f"{key} should be enabled by migration 0050"
        assert feature_enabled(key, user=user) is True

    client.force_login(user)
    for url in (
        reverse("portability:exports"),
        reverse("portability:imports"),
        reverse("api-schema"),
        reverse("offline:manifest"),
        reverse("offline:shell"),
    ):
        assert client.get(url).status_code == 200, f"expected 200 on {url}"

    # Remains fully database-dynamic: disabling a DB row hides its route again.
    FeatureFlag.objects.filter(key="rest_api").update(enabled=False)
    cache.clear()
    assert client.get(reverse("api-schema")).status_code == 404
