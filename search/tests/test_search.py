import pytest
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.db import connection
from django.urls import reverse

from core.models import FeatureFlag, Setting
from core.models import Role, RoleAssignment
from learning_logs.models import ContentTag, Entry, Tag, Topic
from search.indexing import index_object, reindex_all
from search.models import SearchDocument
from search.services import safe_snippet, search_documents
from analytics.models import LearningEvent

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(db):
    user = User.objects.create_user(username='search-owner', password='secret123')
    RoleAssignment.objects.create(role=Role.objects.get(name='owner'), user=user)
    return user


@pytest.fixture
def other(db):
    user = User.objects.create_user(username='search-other', password='secret123')
    RoleAssignment.objects.create(role=Role.objects.get(name='owner'), user=user)
    return user


@pytest.fixture(autouse=True)
def search_flags():
    cache.clear()
    FeatureFlag.objects.update_or_create(key='search', defaults={'enabled': True, 'rollout': {}})
    FeatureFlag.objects.update_or_create(key='command_palette', defaults={'enabled': True, 'rollout': {}})
    yield
    cache.clear()


def indexed_entry(user, text, title='', topic_text='Kiswahili'):
    topic = Topic.objects.create(owner=user, text=topic_text)
    entry = Entry.objects.create(topic=topic, title=title, body_markdown=text)
    index_object('learning_logs.entry', entry.pk)
    return topic, entry


def test_reindex_is_idempotent_and_indexes_swahili(user):
    topic, entry = indexed_entry(user, 'Elimu ya mazingira ni muhimu kwa jamii.')
    entry_ct = ContentType.objects.get_for_model(Entry)
    assert index_object('learning_logs.entry', entry.pk)
    assert SearchDocument.objects.filter(owner=user, content_type=entry_ct, object_id=entry.pk).count() == 1
    assert reindex_all(chunk_size=1) == 2
    assert SearchDocument.objects.filter(owner=user, content_type=entry_ct, object_id=entry.pk).count() == 1
    assert search_documents(user, 'mazingira').filter(object_id=entry.pk).exists()


def test_saves_enqueue_indexing_only_after_commit(user, monkeypatch):
    from search.tasks import index_search_document, index_topic_entries

    callbacks = []
    indexed = []
    topic_batches = []
    monkeypatch.setattr('search.indexing.transaction.on_commit', callbacks.append)
    monkeypatch.setattr(index_search_document, 'delay', lambda *args: indexed.append(args))
    monkeypatch.setattr(index_topic_entries, 'delay', lambda *args: topic_batches.append(args))
    topic = Topic.objects.create(owner=user, text='Deferred topic')
    entry = Entry.objects.create(topic=topic, body_markdown='Deferred body')
    assert not indexed
    for callback in callbacks:
        callback()
    assert ('learning_logs.topic', topic.pk) in indexed
    assert ('learning_logs.entry', entry.pk) in indexed
    assert topic_batches == [(topic.pk,)]


def test_results_are_owner_scoped_and_hide_trash_then_restore(user, other):
    _, private_entry = indexed_entry(other, 'mysterious cobalt elephant')
    own_topic, own_entry = indexed_entry(user, 'mysterious cobalt elephant')
    assert set(search_documents(user, 'mysterious cobalt').values_list('object_id', flat=True)) == {own_entry.pk}
    own_entry.delete()
    assert not search_documents(user, 'mysterious cobalt').filter(object_id=own_entry.pk).exists()
    own_entry.refresh_from_db()
    own_entry.deleted_at = None
    own_entry.deleted_by = None
    own_entry.save(update_fields=['deleted_at', 'deleted_by'])
    assert search_documents(user, 'mysterious cobalt').filter(object_id=own_entry.pk).exists()
    assert not search_documents(user, 'mysterious cobalt').filter(object_id=private_entry.pk).exists()


def test_reindex_removes_a_previous_owner_document(user, other):
    topic, entry = indexed_entry(user, 'transferable knowledge')
    topic.owner = other
    topic.save(update_fields=['owner'])
    index_object('learning_logs.topic', topic.pk)
    index_object('learning_logs.entry', entry.pk)
    assert not SearchDocument.objects.filter(owner=user, object_id=entry.pk).exists()
    assert SearchDocument.objects.filter(owner=other, object_id=entry.pk).exists()


def test_short_query_is_empty_and_snippet_escapes_untrusted_markup(user):
    _, entry = indexed_entry(user, '<script>alert(1)</script> elimu ya lugha')
    assert not search_documents(user, 'x').exists()
    assert '<script>' not in safe_snippet('<script>bad</script>⟦elimu⟧')
    assert '<mark>elimu</mark>' in safe_snippet('⟦elimu⟧')


def test_search_run_event_never_stores_the_query(user, client):
    indexed_entry(user, 'private query phrase')
    client.force_login(user)

    response = client.get(reverse('search:results'), {'q': 'private query phrase'})

    assert response.status_code == 200
    event = LearningEvent.objects.get(user=user, kind=LearningEvent.SEARCH_RUN)
    assert event.metadata == {}
    assert event.content_type_id is None
    assert event.object_id is None
    assert 'private query phrase' not in str(event.metadata)


def test_fuzzy_typo_finds_indexed_entry(user):
    _, entry = indexed_entry(user, 'Python ni lugha nzuri ya programu')
    assert search_documents(user, 'Pythno').filter(object_id=entry.pk).exists()


def test_tag_and_topic_query_filters_are_applied(user):
    _, tagged_entry = indexed_entry(
        user, 'sharedterm tagged body', 'Tag result', topic_text='Python research'
    )
    _, other_entry = indexed_entry(
        user, 'sharedterm another body', 'Other result', topic_text='Kiswahili research'
    )
    tag = Tag.objects.create(owner=user, name='Research', slug='research')
    ContentTag.objects.create(
        tag=tag, content_type=ContentType.objects.get_for_model(Entry), object_id=tagged_entry.pk,
    )
    assert search_documents(user, 'sharedterm tag:research').filter(object_id=tagged_entry.pk).exists()
    assert not search_documents(user, 'sharedterm tag:research').filter(object_id=other_entry.pk).exists()
    assert search_documents(user, 'sharedterm topic:Python').filter(object_id=tagged_entry.pk).exists()
    assert not search_documents(user, 'sharedterm topic:Python').filter(object_id=other_entry.pk).exists()


def test_query_is_bounded_to_200_characters(user):
    _, entry = indexed_entry(user, 'a' * 150 + ' Kiswahili')
    assert search_documents(user, 'x' * 201 + 'Kiswahili').count() == 0


def test_search_and_palette_routes_obey_flags(user):
    client = Client()
    client.force_login(user)
    page = client.get(reverse('search:results'), {'q': 'notes'})
    palette = client.get(reverse('search:palette'), {'q': 'notes'})
    assert page.status_code == 200 and b'data-palette' in page.content
    assert b'New topic' in palette.content and b'Go to Topics' in palette.content
    FeatureFlag.objects.filter(key='search').update(enabled=False)
    cache.clear()
    assert client.get(reverse('search:results'), {'q': 'notes'}).status_code == 404
    FeatureFlag.objects.filter(key='search').update(enabled=True)
    FeatureFlag.objects.filter(key='command_palette').update(enabled=False)
    cache.clear()
    assert client.get(reverse('search:palette'), {'q': 'notes'}).status_code == 404


def test_warm_search_page_stays_within_its_query_budget(user):
    indexed_entry(user, 'budgeted search note', title='Budget')
    client = Client()
    client.force_login(user)
    url = reverse('search:results')
    client.get(url, {'q': 'budgeted'})  # warm flags, settings, and content types

    with CaptureQueriesContext(connection) as captured:
        response = client.get(url, {'q': 'budgeted'})

    assert response.status_code == 200
    assert len(captured) <= 12, '\n'.join(query['sql'] for query in captured)


def test_live_page_size_setting_changes_pagination(user):
    for i in range(3):
        _, entry = indexed_entry(user, f'commonterm detail {i}')
    Setting.objects.update_or_create(
        key='search.page_size', scope_type='global', scope_id=None,
        defaults={'value': 1, 'value_type': 'int'},
    )
    client = Client()
    client.force_login(user)
    response = client.get(reverse('search:results'), {'q': 'commonterm'})
    assert response.context['page_obj'].paginator.per_page == 1
