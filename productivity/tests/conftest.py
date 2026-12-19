import pytest
from django.contrib.auth.models import User
from core.models import FeatureFlag


@pytest.fixture
def user(db):
    return User.objects.create_user(username='focus-user', password='secret')


@pytest.fixture
def productivity_enabled(db):
    for key in ('tasks', 'calendar', 'pomodoro'):
        FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': True, 'rollout': {}})
