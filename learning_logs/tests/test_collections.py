import re

import pytest
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.urls import reverse

from core.models import FeatureFlag, Setting
from learning_logs import collections
from learning_logs.models import Bookmark, CollectionItem, Entry, Topic

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(db):
    from django.contrib.auth.models import User
    return User.objects.create_user(username='collector', password='secret123')


@pytest.fixture
def other(db):
    from django.contrib.auth.models import User
    return User.objects.create_user(username='other-collector', password='secret123')


@pytest.fixture(autouse=True)
def enable_flags():
    cache.clear()
    for key in ('collections', 'bookmarks'):
        FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': True, 'rollout': {}})
    yield
    cache.clear()


def test_depth_cap_and_cycle_rejection(user):
    Setting.objects.update_or_create(key='collections.max_depth', scope_type='global', scope_id=None,
                                     defaults={'value': 2, 'value_type': 'int'})
    cache.clear()
    root = collections.create_collection(user, 'Root')
    child = collections.create_collection(user, 'Child', root)
    with pytest.raises(ValidationError, match='depth'):
        collections.create_collection(user, 'Too deep', child)
    with pytest.raises(ValidationError, match='beneath itself'):
        collections.move_collection(user, root.pk, 'into', child.pk)


def test_add_is_owner_scoped_and_trashed_targets_are_hidden(user, other):
    collection = collections.create_collection(user, 'Study')
    foreign = Topic.objects.create(owner=other, text='Private')
    with pytest.raises(Topic.DoesNotExist):
        collections.add_item(user, collection.pk, 'topic', foreign.pk)
    topic = Topic.objects.create(owner=user, text='Visible')
    item = collections.add_item(user, collection.pk, 'topic', topic.pk)
    assert collections.add_item(user, collection.pk, 'topic', topic.pk).pk == item.pk
    topic.delete()
    assert collections.live_items(collection) == []
    assert CollectionItem.objects.filter(pk=item.pk).exists()


def test_item_cap_and_bookmark_toggle_are_enforced(user):
    collection = collections.create_collection(user, 'Study')
    Setting.objects.update_or_create(key='collections.max_items', scope_type='global', scope_id=None,
                                     defaults={'value': 1, 'value_type': 'int'})
    cache.clear()
    topic1 = Topic.objects.create(owner=user, text='One')
    topic2 = Topic.objects.create(owner=user, text='Two')
    collections.add_item(user, collection.pk, 'topic', topic1.pk)
    with pytest.raises(ValidationError, match='limit'):
        collections.add_item(user, collection.pk, 'topic', topic2.pk)
    assert collections.toggle_bookmark(user, 'topic', topic1.pk) is True
    assert collections.toggle_bookmark(user, 'topic', topic1.pk) is False
    assert not Bookmark.objects.filter(owner=user).exists()


def test_routes_are_owner_scoped_and_flags_hide_features(user, other):
    from django.test import Client
    client = Client()
    client.force_login(user)
    private = collections.create_collection(other, 'Private')
    assert client.get(reverse('learning_logs:collection', args=[private.pk])).status_code == 404
    FeatureFlag.objects.filter(key='collections').update(enabled=False)
    FeatureFlag.objects.filter(key='bookmarks').update(enabled=False)
    cache.clear()
    assert client.get(reverse('learning_logs:collections')).status_code == 404
    assert client.get(reverse('learning_logs:bookmarks')).status_code == 404


def test_bookmark_fragment_and_collections_pages_render_without_javascript(user):
    from django.test import Client
    topic = Topic.objects.create(owner=user, text='Example')
    client = Client()
    client.force_login(user)
    entry = Entry.objects.create(topic=topic, title='Entry', body_markdown='Body')
    topic_page = client.get(reverse('learning_logs:topic', args=[topic.pk]))
    assert topic_page.status_code == 200
    assert b'aria-pressed="false"' in topic_page.content
    assert f'entry/{entry.pk}/toggle/'.encode() in topic_page.content
    response = client.post(
        reverse('learning_logs:bookmark_toggle', args=['topic', topic.pk]),
        HTTP_HX_REQUEST='true',
    )
    assert response.status_code == 200
    assert b'aria-pressed="true"' in response.content
    assert 'HX-Request' in response.headers['Vary']
    assert client.get(reverse('learning_logs:bookmarks')).status_code == 200

    collection = collections.create_collection(user, 'Review')
    response = client.post(reverse('learning_logs:collection_add'), {
        'collection': collection.pk, 'kind': 'topic', 'object_id': topic.pk,
        'next': reverse('learning_logs:topic', args=[topic.pk]),
    })
    assert response.status_code == 302
    assert client.get(reverse('learning_logs:collections')).status_code == 200
    assert client.get(reverse('learning_logs:collection', args=[collection.pk])).status_code == 200


def test_collection_move_controls_render_as_explicit_submit_buttons(user):
    from django.test import Client

    collections.create_collection(user, 'Accessible controls')
    client = Client()
    client.force_login(user)

    response = client.get(reverse('learning_logs:collections'))
    assert response.status_code == 200
    html = response.content.decode()
    move_buttons = re.findall(r'<button\b[^>]*aria-label="Move (?:up|down)"[^>]*>', html)
    assert len(move_buttons) == 2
    assert all(re.search(r'\btype="submit"', button) for button in move_buttons)


def test_collection_and_bookmark_posts_reject_external_return_urls(user):
    from django.test import Client
    topic = Topic.objects.create(owner=user, text='Local')
    collection = collections.create_collection(user, 'Local collection')
    client = Client()
    client.force_login(user)
    response = client.post(reverse('learning_logs:collection_add'), {
        'collection': collection.pk, 'kind': 'topic', 'object_id': topic.pk,
        'next': 'https://outside.example/redirect',
    })
    assert response.url == reverse('learning_logs:collections')
    response = client.post(reverse('learning_logs:bookmark_toggle', args=['topic', topic.pk]), {
        'next': 'https://outside.example/redirect',
    })
    assert response.url == reverse('learning_logs:bookmarks')
