import pytest
from django.contrib.auth.models import User

from core.models import FeatureFlag
from core.rbac import assign_owner_role
from learning_logs.models import Entry, Topic


@pytest.fixture
def user(db):
    user = User.objects.create_user(
        username='assessment-owner', password='assessment-pass-123'
    )
    assign_owner_role(user)
    return user


@pytest.fixture
def other_user(db):
    return User.objects.create_user(
        username='assessment-other', password='assessment-pass-123'
    )


@pytest.fixture
def topic(user):
    return Topic.objects.create(owner=user, text='Biology')


@pytest.fixture
def entry(topic):
    return Entry.objects.create(
        topic=topic,
        title='Cell walls',
        body_markdown='Plant cells have a cellulose wall.',
    )


@pytest.fixture
def flashcards_enabled(db):
    return FeatureFlag.objects.update_or_create(
        key='flashcards', defaults={'enabled': True, 'rollout': {}}
    )[0]

