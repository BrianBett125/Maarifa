"""G1.7 guards: domain routes use grants in addition to owner scoping."""

import ast
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from core.models import Role, RoleAssignment, FeatureFlag
from learning_logs import collections as collections_service, trash as trash_service
from learning_logs.models import Attachment, Entry, EntryTemplate, Tag, Topic

pytestmark = pytest.mark.django_db


def _assign(user, name):
    role = Role.objects.get(name=name)
    RoleAssignment.objects.create(role=role, user=user)


def test_each_authenticated_domain_view_declares_a_permission_guard():
    root = Path(__file__).resolve().parents[2]
    for relative, helper_names in (
        ('learning_logs/views.py', {
            '_require_permission', '_require_permissions', '_require_any_permission',
        }),
        ('search/views.py', {'_require_search_access'}),
    ):
        tree = ast.parse((root / relative).read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not any(
                isinstance(decorator, ast.Name) and decorator.id == 'login_required'
                for decorator in node.decorator_list
            ):
                continue
            calls = {
                child.func.id for child in ast.walk(node)
                if isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
            }
            assert calls & helper_names, f'{relative}:{node.name} has no domain permission guard'


def test_domain_modules_never_read_django_staff_flags():
    root = Path(__file__).resolve().parents[2]
    for app in ('core', 'learning_logs', 'search'):
        for path in (root / app).rglob('*.py'):
            if 'tests' in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding='utf-8'))
            forbidden = [
                node for node in ast.walk(tree)
                if (
                    isinstance(node, ast.Attribute)
                    and node.attr in {'is_staff', 'is_superuser'}
                ) or (
                    isinstance(node, ast.keyword)
                    and node.arg in {'is_staff', 'is_superuser'}
                ) or (
                    isinstance(node, ast.Name)
                    and node.id in {'is_staff', 'is_superuser'}
                ) or (
                    isinstance(node, ast.Constant)
                    and node.value in {'is_staff', 'is_superuser'}
                )
            ]
            assert not forbidden, f'{path.relative_to(root)} reads a Django staff flag'


def test_viewer_can_read_owned_content_but_cannot_write_it(client):
    viewer = User.objects.create_user(username='g17-viewer', password='viewer-pass-123')
    _assign(viewer, 'viewer')
    topic = Topic.objects.create(owner=viewer, text='Private notes')
    entry = Entry.objects.create(topic=topic, title='Read only', body_markdown='Body')
    for flag in ('version_history',):
        FeatureFlag.objects.update_or_create(
            key=flag, defaults={'enabled': True, 'rollout': {}},
        )
    client.force_login(viewer)

    assert client.get(reverse('learning_logs:topics')).status_code == 200
    assert client.get(reverse('learning_logs:topic', args=[topic.pk])).status_code == 200
    assert client.get(reverse('learning_logs:entry_history', args=[entry.pk])).status_code == 200
    assert client.get(reverse('learning_logs:new_entry', args=[topic.pk])).status_code == 403
    assert client.get(reverse('learning_logs:edit_entry', args=[entry.pk])).status_code == 403
    assert client.get(reverse('learning_logs:edit_topic', args=[topic.pk])).status_code == 403
    assert client.post(reverse('learning_logs:delete_topic', args=[topic.pk])).status_code == 403
    topic.refresh_from_db()
    assert topic.deleted_at is None


def test_owner_scope_returns_404_before_permission_denial(client):
    owner = User.objects.create_user(username='g17-owner', password='owner-pass-123')
    stranger = User.objects.create_user(username='g17-stranger', password='stranger-pass-123')
    _assign(owner, 'owner')
    _assign(stranger, 'viewer')
    topic = Topic.objects.create(owner=owner, text='Not yours')
    entry = Entry.objects.create(topic=topic, body_markdown='Private')
    FeatureFlag.objects.update_or_create(
        key='bookmarks', defaults={'enabled': True, 'rollout': {}},
    )
    client.force_login(stranger)

    assert client.get(reverse('learning_logs:topic', args=[topic.pk])).status_code == 404
    assert client.get(reverse('learning_logs:edit_entry', args=[entry.pk])).status_code == 404
    assert client.post(reverse('learning_logs:bookmark_toggle', args=['entry', entry.pk])).status_code == 404


def test_two_user_route_walk_hides_every_foreign_domain_object(client):
    owner = User.objects.create_user(username='route-walk-owner', password='owner-pass-123')
    stranger = User.objects.create_user(username='route-walk-stranger', password='stranger-pass-123')
    _assign(owner, 'owner')
    _assign(stranger, 'viewer')
    topic = Topic.objects.create(owner=owner, text='Foreign topic')
    entry = Entry.objects.create(topic=topic, title='Foreign entry', body_markdown='Body')
    attachment = Attachment.objects.create(
        entry=entry, file='missing/foreign.txt', original_name='foreign.txt',
        content_type='text/plain', size=4, status=Attachment.STATUS_READY,
        thumbnails={'small': 'missing/foreign.jpg'},
    )
    tag = Tag.objects.create(owner=owner, name='Foreign tag', slug='foreign-tag')
    foreign_collection = collections_service.create_collection(owner, 'Foreign collection')
    foreign_template = EntryTemplate.objects.create(
        owner=owner, name='Foreign template', body_markdown='Private template',
    )
    own_collection = collections_service.create_collection(stranger, 'My collection')
    trashed_topic = Topic.objects.create(owner=owner, text='Trashed foreign topic')
    trash_service.soft_delete_topic(trashed_topic, owner)
    trashed_entry = Entry.objects.create(topic=topic, body_markdown='Trashed foreign entry')
    trash_service.soft_delete_entry(trashed_entry, owner)

    for key in (
        'attachments', 'bookmarks', 'collections', 'entry_templates', 'internal_links', 'tags',
        'trash', 'version_history', 'rich_editor', 'search', 'command_palette',
    ):
        FeatureFlag.objects.update_or_create(
            key=key, defaults={'enabled': True, 'rollout': {}},
        )
    client.force_login(stranger)

    requests = [
        ('GET', reverse('learning_logs:topic', args=[topic.pk]), {}),
        ('GET', reverse('learning_logs:edit_topic', args=[topic.pk]), {}),
        ('GET', reverse('learning_logs:delete_topic', args=[topic.pk]), {}),
        ('GET', reverse('learning_logs:new_entry', args=[topic.pk]), {}),
        ('GET', reverse('learning_logs:edit_entry', args=[entry.pk]), {}),
        ('GET', reverse('learning_logs:template_picker'), {'topic': topic.pk}),
        ('POST', reverse('learning_logs:save_as_template', args=[entry.pk]), {'name': 'No'}),
        ('GET', reverse('learning_logs:template_edit', args=[foreign_template.pk]), {}),
        ('POST', reverse('learning_logs:template_delete', args=[foreign_template.pk]), {}),
        ('GET', reverse('learning_logs:entry_history', args=[entry.pk]), {}),
        ('GET', reverse('learning_logs:entry_version', args=[entry.pk, 1]), {}),
        ('GET', reverse('learning_logs:entry_diff', args=[entry.pk]), {'a': 1, 'b': 1}),
        ('POST', reverse('learning_logs:restore_entry_version', args=[entry.pk, 1]), {'version': 1}),
        ('POST', reverse('learning_logs:pin_entry_version', args=[entry.pk, 1]), {'pinned': 'true'}),
        ('GET', reverse('learning_logs:delete_entry', args=[entry.pk]), {}),
        ('POST', reverse('learning_logs:restore_topic', args=[trashed_topic.pk]), {}),
        ('POST', reverse('learning_logs:restore_entry', args=[trashed_entry.pk]), {}),
        ('POST', reverse('learning_logs:purge_item', args=['topic', trashed_topic.pk]), {}),
        ('POST', reverse('learning_logs:purge_item', args=['entry', trashed_entry.pk]), {}),
        ('POST', reverse('learning_logs:set_tags', args=['topic', topic.pk]), {'tag_names': 'x'}),
        ('POST', reverse('learning_logs:tag_rename', args=[tag.pk]), {'name': 'Changed'}),
        ('POST', reverse('learning_logs:tag_merge', args=[tag.pk]), {'target_id': tag.pk}),
        ('POST', reverse('learning_logs:tag_delete', args=[tag.pk]), {}),
        ('GET', reverse('learning_logs:topic_backlinks', args=[topic.pk]), {}),
        ('GET', reverse('learning_logs:entry_backlinks', args=[entry.pk]), {}),
        ('POST', reverse('learning_logs:transition_workflow', args=['topic', topic.pk]), {'to_state': 'Draft'}),
        ('POST', reverse('learning_logs:upload_attachment', args=[entry.pk]), {}),
        ('POST', reverse('learning_logs:presign_attachment', args=[entry.pk]), {}),
        ('POST', reverse('learning_logs:confirm_attachment', args=[attachment.pk]), {}),
        ('GET', reverse('learning_logs:attachment_status', args=[attachment.pk]), {}),
        ('GET', reverse('learning_logs:attachment_thumbnail', args=[attachment.pk, 'small']), {}),
        ('GET', reverse('learning_logs:serve_attachment', args=[attachment.pk]), {}),
        ('GET', reverse('learning_logs:delete_attachment', args=[attachment.pk]), {}),
        ('GET', reverse('learning_logs:collection', args=[foreign_collection.pk]), {}),
        ('POST', reverse('learning_logs:collection_move', args=[foreign_collection.pk]), {'direction': 'up'}),
        ('POST', reverse('learning_logs:collection_move', args=[own_collection.pk]), {
            'direction': 'down', 'parent': foreign_collection.pk,
        }),
        ('POST', reverse('learning_logs:collection_add'), {
            'collection': own_collection.pk, 'kind': 'topic', 'object_id': topic.pk,
        }),
        ('POST', reverse('learning_logs:collection_add'), {
            'name': 'Child', 'parent': foreign_collection.pk,
        }),
        ('POST', reverse('learning_logs:bookmark_toggle', args=['entry', entry.pk]), {}),
    ]
    for method, url, data in requests:
        response = getattr(client, method.lower())(url, data)
        assert response.status_code == 404, f'{method} {url} returned {response.status_code}'

    own_surface = [
        ('GET', reverse('learning_logs:topics'), {}, 200),
        ('GET', reverse('learning_logs:new_topic'), {}, 403),
        ('GET', reverse('learning_logs:trash'), {}, 200),
        ('GET', reverse('learning_logs:tag_suggest'), {'q': 'Foreign'}, 403),
        ('GET', reverse('learning_logs:tags'), {}, 403),
        ('POST', reverse('learning_logs:preview_markdown'), {'body_markdown': 'note'}, 403),
        ('GET', reverse('learning_logs:link_targets'), {'q': 'Foreign'}, 200),
        ('GET', reverse('learning_logs:collections'), {}, 200),
        ('GET', reverse('learning_logs:bookmarks'), {}, 200),
        ('POST', reverse('learning_logs:empty_trash'), {}, 403),
        ('GET', reverse('search:results'), {'q': 'Foreign'}, 200),
        ('GET', reverse('search:palette'), {'q': 'Foreign'}, 200),
    ]
    for method, url, data, status in own_surface:
        response = getattr(client, method.lower())(url, data)
        assert response.status_code == status, f'{method} {url} returned {response.status_code}'
    assert b'Foreign entry' not in client.get(reverse('search:results'), {'q': 'Foreign'}).content
