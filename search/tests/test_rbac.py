"""Search results require the grants for both kinds of content they expose."""

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.urls import reverse

from core.models import FeatureFlag, Permission, Role, RoleAssignment

pytestmark = pytest.mark.django_db


def test_search_endpoints_require_topic_and_entry_read_permissions(client):
    user = User.objects.create_user(username='topic-only-searcher', password='search-pass-123')
    role = Role.objects.create(name='topic-only-searcher')
    role.permissions.add(Permission.objects.get(codename='topic.view'))
    RoleAssignment.objects.create(role=role, user=user)
    for key in ('search', 'command_palette'):
        FeatureFlag.objects.update_or_create(
            key=key, defaults={'enabled': True, 'rollout': {}},
        )
    cache.clear()
    client.force_login(user)

    assert client.get(reverse('search:results'), {'q': 'biology'}).status_code == 403
    assert client.get(reverse('search:palette'), {'q': 'biology'}).status_code == 403
