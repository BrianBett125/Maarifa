import pytest
from django.contrib.auth.models import User
from django.core.cache import cache

from paths.models import Lesson, Module, Roadmap


@pytest.fixture(autouse=True)
def clear_path_config_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def user(db):
    return User.objects.create_user(username='path-owner', password='pass-12345')


@pytest.fixture
def roadmap(user):
    return Roadmap.objects.create(owner=user, title='Learn Django')


@pytest.fixture
def module(roadmap):
    return Module.objects.create(roadmap=roadmap, title='Basics', position=1)


@pytest.fixture
def lesson_factory(module):
    def create(title, position):
        return Lesson.objects.create(module=module, title=title, position=position)
    return create
