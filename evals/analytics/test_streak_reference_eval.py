"""Reference table eval for local calendar streak behavior."""

from datetime import date, datetime, timezone

import pytest
from django.contrib.auth.models import User
from core.rbac import assign_owner_role

from analytics.goals import streak_snapshot
from analytics.models import DailyAggregate

pytestmark = pytest.mark.django_db


@pytest.fixture
def user():
    account = User.objects.create_user('streak-reference-user', password='pass-12345')
    assign_owner_role(account)
    return account


@pytest.mark.parametrize(('days', 'today', 'expected'), [
    ([date(2026, 3, 7), date(2026, 3, 9)], datetime(2026, 3, 9, 15, tzinfo=timezone.utc), 2),
    ([date(2026, 12, 14), date(2026, 12, 16), date(2026, 12, 17)], datetime(2026, 12, 17, 8, tzinfo=timezone.utc), 3),
    ([date(2026, 12, 14), date(2026, 12, 17)], datetime(2026, 12, 17, 20, tzinfo=timezone.utc), 1),
])
def test_streak_reference_table(user, days, today, expected):
    for day in days:
        DailyAggregate.objects.create(user=user, date=day, events=1)
    assert streak_snapshot(user, now=today)['current'] == expected
