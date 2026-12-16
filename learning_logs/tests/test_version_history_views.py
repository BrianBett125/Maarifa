"""G1.2 route, rollout, and accessible history controls."""

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse

from core.models import FeatureFlag
from learning_logs.editing import save_entry
from learning_logs.models import Entry, EntryVersion, Topic

pytestmark = pytest.mark.django_db

_CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
                      'LOCATION': 'entry-history-view-tests'}}


@pytest.fixture(autouse=True)
def isolated_cache():
    with override_settings(CACHES=_CACHES):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture
def user(db):
    return User.objects.create_user(username='history-owner', password='pass')


@pytest.fixture
def other_user(db):
    return User.objects.create_user(username='history-other', password='pass')


@pytest.fixture
def history_entry(user):
    topic = Topic.objects.create(owner=user, text='History topic')
    return Entry.objects.create(topic=topic, title='First title', body_markdown='First **body**.')


def enable_history():
    FeatureFlag.objects.update_or_create(
        key='version_history', defaults={'enabled': True, 'rollout': {}}
    )


def test_history_flag_hides_route_and_topic_control(client, user, history_entry):
    client.force_login(user)
    response = client.get(reverse('learning_logs:entry_history', args=[history_entry.pk]))
    assert response.status_code == 404
    topic_response = client.get(reverse('learning_logs:topic', args=[history_entry.topic_id]))
    assert b'Version history' not in topic_response.content


def test_every_history_endpoint_is_blocked_when_flag_is_off(client, user, history_entry):
    client.force_login(user)
    routes = [
        ('entry_history', [history_entry.pk]),
        ('entry_version', [history_entry.pk, 1]),
        ('entry_diff', [history_entry.pk]),
        ('restore_entry_version', [history_entry.pk, 1]),
        ('pin_entry_version', [history_entry.pk, 1]),
    ]
    for name, args in routes:
        url = reverse(f'learning_logs:{name}', args=args)
        request = client.post if name.startswith(('restore_', 'pin_')) else client.get
        assert request(url, {'version': 1, 'pinned': 'true'}).status_code == 404


def test_history_routes_require_login_and_mutations_require_post(client, user, history_entry):
    history_url = reverse('learning_logs:entry_history', args=[history_entry.pk])
    assert client.get(history_url).status_code == 302

    enable_history()
    client.force_login(user)
    restore_url = reverse('learning_logs:restore_entry_version', args=[history_entry.pk, 1])
    pin_url = reverse('learning_logs:pin_entry_version', args=[history_entry.pk, 1])
    assert client.get(restore_url).status_code == 405
    assert client.get(pin_url).status_code == 405


def test_version_and_diff_views_hide_another_owners_content(client, user, other_user, history_entry):
    enable_history()
    save_entry(entry_id=history_entry.pk, owner=user, expected_version=1,
               title='Private second title', body_markdown='Private second body.')
    client.force_login(other_user)
    version_url = reverse('learning_logs:entry_version', args=[history_entry.pk, 1])
    diff_url = reverse('learning_logs:entry_diff', args=[history_entry.pk])
    assert client.get(version_url).status_code == 404
    assert client.get(diff_url, {'a': 1, 'b': 2}).status_code == 404


def test_history_is_owner_scoped_and_renders_history_diff_and_restore(client, user, other_user, history_entry):
    enable_history()
    save_entry(entry_id=history_entry.pk, owner=user, expected_version=1,
               title='Second title', body_markdown='Second body.')
    client.force_login(other_user)
    assert client.get(reverse('learning_logs:entry_history', args=[history_entry.pk])).status_code == 404

    client.force_login(user)
    history_url = reverse('learning_logs:entry_history', args=[history_entry.pk])
    response = client.get(history_url)
    assert response.status_code == 200
    assert b'Revision 1' in response.content
    assert b'aria-pressed="false"' in response.content
    assert b'name="version" value="2"' in response.content

    diff = client.get(reverse('learning_logs:entry_diff', args=[history_entry.pk]), {'a': 1, 'b': 2})
    assert diff.status_code == 200
    assert b'<del>' in diff.content and b'First' in diff.content
    assert b'<ins>' in diff.content and b'Second' in diff.content

    restored = client.post(reverse('learning_logs:restore_entry_version', args=[history_entry.pk, 1]), {'version': 2})
    assert restored.status_code == 302
    history_entry.refresh_from_db()
    assert (history_entry.title, history_entry.body_markdown, history_entry.version) == (
        'First title', 'First **body**.', 3
    )
    assert EntryVersion.objects.filter(entry=history_entry).count() == 2


def test_pin_and_invalid_revision_routes(client, user, history_entry):
    enable_history()
    save_entry(entry_id=history_entry.pk, owner=user, expected_version=1,
               title='Second title', body_markdown='Second body.')
    client.force_login(user)
    pin_url = reverse('learning_logs:pin_entry_version', args=[history_entry.pk, 1])
    assert client.post(pin_url, {'pinned': 'true'}).status_code == 302
    assert EntryVersion.objects.get(entry=history_entry, revision=1).pinned is True
    assert client.get(reverse('learning_logs:entry_version', args=[history_entry.pk, 99])).status_code == 404


def test_invalid_diff_restore_and_pin_requests_are_not_exposed(client, user, history_entry):
    enable_history()
    save_entry(entry_id=history_entry.pk, owner=user, expected_version=1,
               title='Second title', body_markdown='Second body.')
    client.force_login(user)
    diff_url = reverse('learning_logs:entry_diff', args=[history_entry.pk])
    restore_url = reverse('learning_logs:restore_entry_version', args=[history_entry.pk, 99])
    pin_url = reverse('learning_logs:pin_entry_version', args=[history_entry.pk, 99])

    assert client.get(diff_url, {'a': 'bad', 'b': 2}).status_code == 404
    assert client.get(diff_url, {'a': 99, 'b': 2}).status_code == 404
    assert client.post(restore_url, {'version': 2}).status_code == 404
    assert client.post(restore_url, {'version': 'bad'}).status_code == 404
    assert client.post(pin_url, {'pinned': 'true'}).status_code == 404


def test_restore_conflict_returns_to_history_with_message(client, user, history_entry):
    enable_history()
    save_entry(entry_id=history_entry.pk, owner=user, expected_version=1,
               title='Second title', body_markdown='Second body.')
    client.force_login(user)
    restore_url = reverse('learning_logs:restore_entry_version', args=[history_entry.pk, 1])

    response = client.post(restore_url, {'version': 1})

    assert response.status_code == 302
    assert response.url == reverse('learning_logs:entry_history', args=[history_entry.pk])
    history = client.get(response.url)
    assert b'changed in another tab' in history.content
