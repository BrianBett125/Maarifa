"""Search onboarding telemetry records the act, never the query."""

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.urls import reverse

from core.models import AuditRecord, FeatureFlag, Role, RoleAssignment


@pytest.mark.django_db
def test_successful_search_is_recorded_without_query_text(client):
    user = User.objects.create_user(username='search-learner', password='pass-12345')
    RoleAssignment.objects.create(role=Role.objects.get(name='owner'), user=user)
    for key in ('search', 'onboarding'):
        FeatureFlag.objects.update_or_create(
            key=key, defaults={'enabled': True, 'rollout': {}}
        )
    cache.clear()
    client.force_login(user)

    response = client.get(reverse('search:results'), {'q': 'private biology question'})
    assert response.status_code == 200
    event = AuditRecord.objects.get(actor=user, action='onboarding.search')
    assert event.target == ''
    assert event.before is None
    assert event.after is None
    assert 'private biology question' not in str(event.__dict__)
