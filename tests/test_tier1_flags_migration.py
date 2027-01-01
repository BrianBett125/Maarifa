"""Verify Tier 1 feature flags are database-backed and enabled by migration."""

import importlib

import pytest
from django.core.cache import cache
from django.urls import reverse

from core.config import feature_enabled
from core.models import FeatureFlag

TIER1_FLAGS = importlib.import_module("core.migrations.0049_enable_tier1_flags").TIER1_FLAGS

pytestmark = pytest.mark.django_db


def test_tier1_flags_enabled_in_db_and_homepage_shows_six_tiles(client, django_user_model):
    user = django_user_model.objects.create_user(
        username="tier1-flag-user", password="strong-password-1"
    )
    for key in TIER1_FLAGS:
        flag = FeatureFlag.objects.get(key=key)
        assert flag.enabled is True, f"{key} should be enabled by migration 0049"
        assert feature_enabled(key, user=user) is True

    # Public homepage now exposes all 6 feature tiles from DB flags.
    home = client.get(reverse("learning_logs:index"))
    assert home.status_code == 200
    assert home.content.decode().count('class="mf-public-feature mf-card"') == 6

    # Remains fully database-dynamic: disabling a DB row hides its route again.
    FeatureFlag.objects.filter(key="tasks").update(enabled=False)
    cache.clear()
    client.force_login(user)
    assert client.get(reverse("productivity:tasks")).status_code == 404
