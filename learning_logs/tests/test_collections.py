import re

import pytest
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.urls import reverse

from core.models import FeatureFlag, Setting
from learning_logs import collections
from learning_logs.models import Bookmark, Collection, CollectionItem, Entry, Topic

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


def test_collection_service_validation_and_reordering(user, other, monkeypatch):
    with pytest.raises(ValidationError, match='Unsupported'):
        collections.target_for(user, 'unsupported', 1)
    with pytest.raises(ValidationError, match='Unsupported'):
        collections._target_type('unsupported')
    with pytest.raises(ValidationError, match='required'):
        collections.create_collection(user, '  ')

    first = collections.create_collection(user, 'First')
    second = collections.create_collection(user, 'Second')
    assert collections.move_collection(user, first.pk, 'up').position == 0
    assert collections.move_collection(user, second.pk, 'up').position == 0
    assert collections.move_collection(user, second.pk, 'down').position == 1
    assert collections.move_collection(user, first.pk, 'down').position == 1
    with pytest.raises(ValidationError, match='Invalid collection move'):
        collections.move_collection(user, first.pk, 'sideways')
    foreign = collections.create_collection(other, 'Foreign parent')
    with pytest.raises(Collection.DoesNotExist):
        collections.create_collection(user, 'Foreign child', parent=foreign)

    monkeypatch.setattr(collections.settings, 'get', lambda *args, **kwargs: 'bad')
    assert collections._max_depth() == 4


def test_move_collection_checks_subtree_depth_and_can_reparent(user):
    Setting.objects.update_or_create(key='collections.max_depth', scope_type='global', scope_id=None,
                                     defaults={'value': 3, 'value_type': 'int'})
    cache.clear()
    source = collections.create_collection(user, 'Source')
    child = collections.create_collection(user, 'Nested', source)
    target = collections.create_collection(user, 'Target')
    deep_parent = collections.create_collection(user, 'Deep parent', target)
    moved = collections.move_collection(user, source.pk, 'into', target.pk)
    assert moved.parent_id == target.pk
    assert child.parent_id == source.pk

    Setting.objects.filter(key='collections.max_depth').update(value=2)
    cache.clear()
    with pytest.raises(ValidationError, match='depth'):
        collections.move_collection(user, source.pk, 'into', deep_parent.pk)


def test_collection_item_invalid_setting_entry_target_and_stale_rows(user, monkeypatch):
    collection = collections.create_collection(user, 'Mixed targets')
    topic = Topic.objects.create(owner=user, text='Entry topic')
    entry = Entry.objects.create(topic=topic, title='Entry')
    item = collections.add_item(user, collection.pk, 'entry', entry.pk)
    assert collections.live_items(collection)[0].target == entry
    with pytest.raises(ValidationError, match='Unsupported'):
        collections.add_item(user, collection.pk, 'unknown', 1)

    Setting.objects.update_or_create(key='collections.max_items', scope_type='global', scope_id=None,
                                     defaults={'value': 1, 'value_type': 'int'})
    cache.clear()
    assert collections.add_item(user, collection.pk, 'entry', entry.pk).pk == item.pk
    monkeypatch.setattr(
        collections.settings,
        'get',
        lambda key, *args, **kwargs: 'bad' if key == 'collections.max_items' else kwargs.get('default'),
    )
    other_topic = Topic.objects.create(owner=user, text='Second topic')
    assert collections.add_item(user, collection.pk, 'topic', other_topic.pk)

    stale = collections.add_item(user, collection.pk, 'topic', other_topic.pk)
    Topic.all_objects.filter(pk=other_topic.pk).delete()
    assert stale in CollectionItem.objects.all()
    assert collections.live_items(collection) == [item]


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


def test_collection_mutations_require_collection_manage_permission(db):
    from django.contrib.auth.models import User
    from django.test import Client

    user = User.objects.create_user(username='read-only-collector', password='secret123')
    collection = collections.create_collection(user, 'Private')
    client = Client()
    client.force_login(user)

    response = client.post(reverse('learning_logs:collection_add'), {'name': 'Not allowed'})
    assert response.status_code == 403
    assert not Collection.objects.filter(owner=user, name='Not allowed').exists()

    response = client.post(
        reverse('learning_logs:collection_move', args=[collection.pk]),
        {'direction': 'up'},
    )
    assert response.status_code == 403
