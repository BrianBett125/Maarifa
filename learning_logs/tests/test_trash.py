"""G0.3 trash, restoration, ownership, and purge gates."""

from datetime import timedelta
import hashlib
import json
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import AuditRecord, FeatureFlag, Setting
from learning_logs import trash as trash_service
from learning_logs.models import Attachment, Entry, Topic
from learning_logs.tasks import purge_trash
from learning_logs.views import TRASH_FLAG

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'learning-logs-trash-tests',
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    with override_settings(CACHES=_CACHES):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture(autouse=True)
def isolated_media_storage(tmp_path):
    storages = {
        'default': {
            'BACKEND': 'django.core.files.storage.FileSystemStorage',
            'OPTIONS': {'location': str(tmp_path), 'base_url': '/media/'},
        },
        'staticfiles': django_settings.STORAGES['staticfiles'],
    }
    with override_settings(STORAGES=storages):
        yield tmp_path


@pytest.fixture
def user(db):
    return User.objects.create_user(username='alice', password='alice-pass-123')


@pytest.fixture
def other_user(db):
    return User.objects.create_user(username='bob', password='bob-pass-123')


@pytest.fixture
def topic(user):
    return Topic.objects.create(text='Learning', owner=user)


def enable_trash():
    FeatureFlag.objects.update_or_create(
        key=TRASH_FLAG, defaults={'enabled': True, 'rollout': {}}
    )


def test_warm_trash_page_stays_within_its_query_budget(client, user, topic):
    enable_trash()
    entry = Entry.objects.create(topic=topic, body_markdown='Budget note')
    trash_service.soft_delete_entry(entry, user)
    client.force_login(user)
    url = reverse('learning_logs:trash')
    client.get(url)  # warm feature, setting, and role-related caches

    with CaptureQueriesContext(connection) as captured:
        response = client.get(url)

    assert response.status_code == 200
    assert len(captured) <= 8, '\n'.join(query['sql'] for query in captured)


def test_live_managers_hide_tombstones_but_all_objects_preserves_them(user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Durable note')
    trash_service.soft_delete_entry(entry, user)

    assert not Entry.objects.filter(pk=entry.pk).exists()
    assert Entry.all_objects.filter(pk=entry.pk).exists()
    assert Topic.objects.filter(pk=topic.pk).exists()


def test_queryset_delete_is_reversible(user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Queryset delete')

    Entry.objects.filter(pk=entry.pk).delete()

    assert not Entry.objects.filter(pk=entry.pk).exists()
    assert Entry.all_objects.filter(pk=entry.pk, deleted_at__isnull=False).exists()


def test_topic_restore_returns_only_entries_deleted_with_that_topic(user, topic):
    older = Entry.objects.create(topic=topic, body_markdown='Already trashed')
    trash_service.soft_delete_entry(older, user)
    live = Entry.objects.create(topic=topic, body_markdown='Live at topic delete')
    original_markdown = live.body_markdown
    original_html = live.body_html

    trash_service.soft_delete_topic(topic, user)
    deleted_topic = Topic.all_objects.get(pk=topic.pk)
    trashed_live = Entry.all_objects.get(pk=live.pk)
    assert trashed_live.deleted_with == deleted_topic.deletion_token
    assert Entry.all_objects.get(pk=older.pk).deleted_with is None

    assert trash_service.restore_topic(deleted_topic, user)
    restored = Entry.objects.get(pk=live.pk)
    assert restored.body_markdown == original_markdown
    assert restored.body_html == original_html
    assert not Entry.objects.filter(pk=older.pk).exists()
    assert Topic.objects.filter(pk=topic.pk).exists()


def test_restore_entry_under_trashed_parent_returns_409(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Separate deletion')
    trash_service.soft_delete_entry(entry, user)
    trash_service.soft_delete_topic(topic, user)
    enable_trash()
    client.force_login(user)

    response = client.post(reverse('learning_logs:restore_entry', args=[entry.pk]))

    assert response.status_code == 409
    assert b'Restore the parent topic first' in response.content
    assert not Entry.objects.filter(pk=entry.pk).exists()


def test_trash_routes_are_flag_gated_and_owner_scoped(client, user, other_user):
    other_topic = Topic.objects.create(text='Private', owner=other_user)
    trash_service.soft_delete_topic(other_topic, other_user)
    client.force_login(user)
    assert client.get(reverse('learning_logs:trash')).status_code == 404

    enable_trash()
    response = client.get(reverse('learning_logs:trash'))
    assert response.status_code == 200
    assert b'Private' not in response.content
    assert client.post(
        reverse('learning_logs:restore_topic', args=[other_topic.pk])
    ).status_code == 404
    assert client.post(
        reverse('learning_logs:purge_item', args=['topic', other_topic.pk])
    ).status_code == 404
    assert Topic.all_objects.filter(pk=other_topic.pk).exists()


def test_trash_fragment_and_live_list_exclude_deleted_items(client, user, topic):
    topic.text = 'Only visible in trash'
    topic.save(update_fields=['text'])
    entry = Entry.objects.create(topic=topic, body_markdown='Out of normal view')
    trash_service.soft_delete_topic(topic, user)
    enable_trash()
    client.force_login(user)

    list_response = client.get(reverse('learning_logs:topics'))
    fragment = client.get(reverse('learning_logs:trash'), HTTP_HX_REQUEST='true')

    assert b'Only visible in trash' not in list_response.content
    assert fragment.status_code == 200
    assert b'id="trash-list"' in fragment.content
    assert b'Only visible in trash' in fragment.content
    assert not Entry.objects.filter(pk=entry.pk).exists()


def test_permanent_delete_get_requires_a_second_post(client, user, topic):
    trash_service.soft_delete_topic(topic, user)
    enable_trash()
    client.force_login(user)

    response = client.get(reverse('learning_logs:purge_item', args=['topic', topic.pk]))

    assert response.status_code == 200
    assert b'This permanently removes the item' in response.content
    assert Topic.all_objects.filter(pk=topic.pk).exists()


def test_empty_trash_get_is_confirmation_only(client, user, topic):
    trash_service.soft_delete_topic(topic, user)
    enable_trash()
    client.force_login(user)

    response = client.get(reverse('learning_logs:empty_trash'))

    assert response.status_code == 200
    assert b'Everything in Trash' in response.content
    assert Topic.all_objects.filter(pk=topic.pk).exists()


def test_restoring_topic_through_route_restores_bundled_entries(client, user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Keep byte for byte')
    before = (entry.body_markdown, entry.body_html, entry.updated_at)
    file_bytes = b'attachment round trip'
    attachment = Attachment.objects.create(
        entry=entry,
        file=SimpleUploadedFile('round-trip.txt', file_bytes),
        original_name='round-trip.txt', content_type='text/plain',
        size=len(file_bytes), checksum=hashlib.sha256(file_bytes).hexdigest(),
    )
    checksum = attachment.checksum
    trash_service.soft_delete_topic(topic, user)
    enable_trash()
    client.force_login(user)

    response = client.post(reverse('learning_logs:restore_topic', args=[topic.pk]))

    assert response.status_code == 302
    entry.refresh_from_db()
    assert (entry.body_markdown, entry.body_html, entry.updated_at) == before
    attachment.refresh_from_db()
    with attachment.file.open('rb') as stored_file:
        assert stored_file.read() == file_bytes
    assert attachment.checksum == checksum
    assert AuditRecord.objects.filter(action='restore', target=f'topic:{topic.pk}').exists()
    assert AuditRecord.objects.filter(action='restore', target=f'entry:{entry.pk}').exists()


def test_htmx_delete_response_contains_the_undo_event(client, user, topic):
    client.force_login(user)

    response = client.post(
        reverse('learning_logs:delete_topic', args=[topic.pk]),
        HTTP_HX_REQUEST='true',
    )

    payload = json.loads(response.headers['HX-Trigger'])
    assert response.status_code == 200
    assert payload['item-deleted']['undoUrl'] == reverse(
        'learning_logs:restore_topic', args=[topic.pk]
    )
    assert b'name="csrfmiddlewaretoken"' in response.content


def test_purge_removes_attachment_file_and_audits_content(client, user, topic, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    entry = Entry.objects.create(topic=topic, body_markdown='Attached note')
    attachment = Attachment.objects.create(
        entry=entry,
        file=SimpleUploadedFile('note.txt', b'attachment bytes', content_type='text/plain'),
        original_name='note.txt', content_type='text/plain', size=16,
    )
    stored_name = attachment.file.name
    assert attachment.file.storage.exists(stored_name)
    trash_service.soft_delete_topic(topic, user)
    enable_trash()
    client.force_login(user)

    response = client.post(reverse('learning_logs:purge_item', args=['topic', topic.pk]))

    assert response.status_code == 302
    assert not Topic.all_objects.filter(pk=topic.pk).exists()
    assert not Entry.all_objects.filter(pk=entry.pk).exists()
    assert not Attachment.objects.filter(pk=attachment.pk).exists()
    assert not attachment.file.storage.exists(stored_name)
    assert AuditRecord.objects.filter(action='purge', target=f'topic:{topic.pk}').exists()
    assert AuditRecord.objects.filter(action='purge', target=f'entry:{entry.pk}').exists()


def test_retention_setting_changes_purge_cutoff(db, user, topic):
    setting, _ = Setting.objects.update_or_create(
        key='trash.retention_days', scope_type='global', scope_id=None,
        defaults={'value': 2, 'value_type': 'int'},
    )
    entry = Entry.objects.create(topic=topic, body_markdown='Expired')
    trash_service.soft_delete_entry(entry, user)
    Entry.all_objects.filter(pk=entry.pk).update(
        deleted_at=timezone.now() - timedelta(days=3)
    )
    enable_trash()

    assert trash_service.purge_expired() == 1
    assert trash_service.purge_expired() == 0
    assert not Entry.all_objects.filter(pk=entry.pk).exists()
    setting.refresh_from_db()
    assert setting.value == 2


def test_daily_task_is_seeded_enabled_and_idempotent(db):
    from core.models import ScheduleConfig

    schedule = ScheduleConfig.objects.get(name='trash.purge')
    assert schedule.enabled is True
    assert schedule.task == 'learning_logs.tasks.purge_trash'
    assert purge_trash.run() == 0
    assert purge_trash.run() == 0


def test_disabled_trash_flag_keeps_expired_rows_and_enabling_purges_them(user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Must survive while dark')
    trash_service.soft_delete_entry(entry, user)
    Entry.all_objects.filter(pk=entry.pk).update(
        deleted_at=timezone.now() - timedelta(days=31)
    )

    assert trash_service.purge_expired() == 0
    assert Entry.all_objects.filter(pk=entry.pk).exists()

    enable_trash()
    assert trash_service.purge_expired() == 1
    assert not Entry.all_objects.filter(pk=entry.pk).exists()


def test_no_view_bypasses_live_managers_with_all_objects():
    source_root = Path(__file__).parents[1]
    # Internal-link extraction must retain target rows while content is in
    # Trash so restore heals links; all such queries remain owner scoped.
    excluded = {'models.py', 'trash.py', 'links.py'}
    for source in source_root.rglob('*.py'):
        if source.name in excluded or {'migrations', 'tests', 'management'} & set(source.parts):
            continue
        assert 'all_objects' not in source.read_text(), (
            f'{source.relative_to(source_root)} bypasses live managers outside trash.py'
        )


def test_owned_item_still_requires_its_rbac_permission(client, user, topic):
    from core.models import Role, RoleAssignment

    entry = Entry.objects.create(topic=topic, body_markdown='Protected action')
    owner_role = Role.objects.get(name='owner')
    RoleAssignment.objects.filter(role=owner_role, user=user).delete()
    editor_role = Role.objects.get(name='viewer')
    RoleAssignment.objects.create(role=editor_role, user=user)
    client.force_login(user)

    response = client.post(reverse('learning_logs:delete_entry', args=[entry.pk]))

    assert response.status_code == 403
    assert Entry.objects.filter(pk=entry.pk).exists()


def test_account_without_an_explicit_role_cannot_delete(client, user, topic):
    from core.models import RoleAssignment

    entry = Entry.objects.create(topic=topic, body_markdown='Legacy account')
    RoleAssignment.objects.filter(user=user).delete()
    client.force_login(user)

    response = client.post(reverse('learning_logs:delete_entry', args=[entry.pk]))

    assert response.status_code == 403
    assert not RoleAssignment.objects.filter(user=user).exists()
    assert Entry.objects.get(pk=entry.pk).deleted_at is None


def test_delete_and_restore_services_are_idempotent(user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Restore me')

    assert trash_service.restore_topic(topic, user) is False
    assert trash_service.restore_entry(entry, user) is False
    assert trash_service.soft_delete_entry(entry, user) is True
    assert trash_service.soft_delete_entry(entry, user) is False
    assert trash_service.restore_entry(entry, user) is True
    assert trash_service.restore_entry(entry, user) is False

    token = trash_service.soft_delete_topic(topic, user)
    assert token is not None
    assert trash_service.soft_delete_topic(topic, user) is None


def test_restore_entry_service_refuses_a_trashed_parent(user, topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Bundled')
    trash_service.soft_delete_entry(entry, user)
    trash_service.soft_delete_topic(topic, user)

    assert trash_service.restore_entry(entry, user) is False
    assert Entry.all_objects.get(pk=entry.pk).deleted_at is not None


def test_invalid_retention_setting_uses_the_default_window(user):
    now = timezone.now()
    Setting.objects.update_or_create(
        key='trash.retention_days', scope_type='global', scope_id=None,
        defaults={'value': 'invalid', 'value_type': 'str'},
    )

    assert trash_service.retention_cutoff(now=now) == now - timedelta(days=30)


def test_empty_trash_purges_only_the_calling_users_rows(user, other_user):
    own_topic = Topic.objects.create(owner=user, text='Own topic')
    own_child = Entry.objects.create(topic=own_topic, body_markdown='Bundled entry')
    own_live_topic = Topic.objects.create(owner=user, text='Other own topic')
    own_standalone = Entry.objects.create(topic=own_live_topic, body_markdown='Standalone')
    foreign_topic = Topic.objects.create(owner=other_user, text='Foreign topic')
    trash_service.soft_delete_topic(own_topic, user)
    trash_service.soft_delete_entry(own_standalone, user)
    trash_service.soft_delete_topic(foreign_topic, other_user)

    assert trash_service.empty_user_trash(user) == 3
    assert not Topic.all_objects.filter(pk=own_topic.pk).exists()
    assert not Entry.all_objects.filter(pk=own_child.pk).exists()
    assert not Entry.all_objects.filter(pk=own_standalone.pk).exists()
    assert Topic.all_objects.filter(pk=foreign_topic.pk).exists()


def test_trash_pagination_clamps_invalid_inputs_and_sorts_titles(user, topic):
    entry = Entry.objects.create(topic=topic, title='A title', body_markdown='Body')
    trash_service.soft_delete_topic(topic, user)
    trash_service.soft_delete_entry(entry, user)

    items, total, page, last_page = trash_service.page_for_user(
        user, page='invalid', per_page='invalid', page_size=1, page_size_max=1
    )

    assert total == 2
    assert page == 1
    assert last_page == 2
    assert len(items) == 1
    assert items[0].kind in {'topic', 'entry'}
    assert items[0].days_left >= 0
