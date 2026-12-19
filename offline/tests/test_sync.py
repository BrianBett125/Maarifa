import json
import uuid
from pathlib import Path

import pytest
from django.urls import reverse

from core.models import FeatureFlag, Role, RoleAssignment
from learning_logs.models import Entry, Topic

pytestmark = pytest.mark.django_db
CONFLICT_CASES = json.loads(
    (Path(__file__).resolve().parents[2] / 'evals' / 'offline' / 'g53_conflicts.json').read_text()
)


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(username='offline-learner')


@pytest.fixture
def offline_user(user):
    for key in ('pwa', 'offline_mode'):
        FeatureFlag.objects.update_or_create(key=key, defaults={'enabled': True, 'rollout': {}})
    owner_role = Role.objects.filter(name='owner').first()
    if owner_role:
        RoleAssignment.objects.get_or_create(
            role=owner_role, user=user, scope_type='global', scope_id=None
        )
    return user


def operation(kind, **payload):
    return {'client_op_id': str(uuid.uuid4()), 'base_version': payload.pop('base_version', None),
            'payload': {'kind': kind, **payload}}


def post(client, device, *operations):
    return client.post(reverse('offline:sync'), data=json.dumps({'device_id': str(device), 'operations': operations}),
                       content_type='application/json')


def test_manifest_and_root_worker_scope(offline_user, client):
    client.force_login(offline_user)
    manifest_response = client.get(reverse('offline:manifest'))
    manifest = manifest_response.json()
    assert manifest['scope'] == '/' and manifest['start_url'].startswith(manifest['scope'])
    assert {'192x192', '512x512'} <= {icon['sizes'] for icon in manifest['icons']}
    response = client.get(reverse('offline:service_worker'))
    assert response['Service-Worker-Allowed'] == '/'
    assert response['Content-Type'].startswith('application/javascript')


def test_sync_create_is_idempotent(offline_user, client):
    topic = Topic.objects.create(owner=offline_user, text='offline')
    client.force_login(offline_user)
    device = uuid.uuid4()
    op = operation('create', topic_id=topic.pk, title='Saved', body_markdown='Offline note')
    first = post(client, device, op).json()['results'][0]
    second = post(client, device, op).json()['results'][0]
    assert first == second
    assert Entry.objects.filter(topic=topic, title='Saved').count() == 1


def test_stale_edit_creates_copy_and_replay_does_not_duplicate(offline_user, client):
    topic = Topic.objects.create(owner=offline_user, text='offline')
    entry = Entry.objects.create(topic=topic, title='Original', body_markdown='server')
    from learning_logs.editing import save_entry
    entry = save_entry(entry_id=entry.pk, owner=offline_user, expected_version=entry.version,
                       title='Newer server version', body_markdown='server')
    client.force_login(offline_user)
    device = uuid.uuid4()
    op = operation('edit', entry_id=entry.pk, title='Offline edit', body_markdown='offline copy', base_version=1)
    result = post(client, device, op).json()['results'][0]
    post(client, device, op)
    entry.refresh_from_db()
    assert entry.title == 'Newer server version'
    assert result['status'] == 'conflict_copy'
    assert Entry.objects.filter(topic=topic, body_markdown='offline copy').count() == 1


def test_current_version_edit_applies_once(offline_user, client):
    topic = Topic.objects.create(owner=offline_user, text='offline')
    entry = Entry.objects.create(topic=topic, title='Original', body_markdown='before')
    client.force_login(offline_user)
    device = uuid.uuid4()
    op = operation('edit', entry_id=entry.pk, title='Updated', body_markdown='after', base_version=1)
    first = post(client, device, op).json()['results'][0]
    second = post(client, device, op).json()['results'][0]
    entry.refresh_from_db()
    assert first == second
    assert first['status'] == 'applied'
    assert (entry.title, entry.body_markdown, entry.version) == ('Updated', 'after', 2)
    assert Entry.objects.filter(topic=topic).count() == 1


def test_operation_result_is_scoped_to_authenticated_user(offline_user, client):
    from django.contrib.auth import get_user_model

    other_user = get_user_model().objects.create_user(username='offline-second-user')
    owner_role = Role.objects.filter(name='owner').first()
    if owner_role:
        RoleAssignment.objects.get_or_create(
            role=owner_role, user=other_user, scope_type='global', scope_id=None
        )
    topic = Topic.objects.create(owner=offline_user, text='private')
    client.force_login(offline_user)
    device, op = uuid.uuid4(), operation('create', topic_id=topic.pk, title='Private', body_markdown='mine')
    created = post(client, device, op).json()['results'][0]
    client.force_login(other_user)
    replay = post(client, device, op).json()['results'][0]
    assert replay['status'] == 'rejected'
    assert replay.get('entry_id') != created.get('entry_id')


def test_foreign_entry_edit_is_rejected_without_mutation(offline_user, client):
    from django.contrib.auth import get_user_model

    other_user = get_user_model().objects.create_user(username='offline-foreign-editor')
    owner_role = Role.objects.filter(name='owner').first()
    if owner_role:
        RoleAssignment.objects.get_or_create(
            role=owner_role, user=other_user, scope_type='global', scope_id=None
        )
    topic = Topic.objects.create(owner=offline_user, text='private')
    entry = Entry.objects.create(topic=topic, title='Private', body_markdown='server')
    client.force_login(other_user)
    result = post(client, uuid.uuid4(), operation(
        'edit', entry_id=entry.pk, title='Stolen', body_markdown='changed', base_version=1,
    )).json()['results'][0]
    entry.refresh_from_db()
    assert result['status'] == 'rejected'
    assert (entry.title, entry.body_markdown, entry.version) == ('Private', 'server', 1)


@pytest.mark.parametrize('case', CONFLICT_CASES, ids=lambda case: case['id'])
def test_offline_conflict_corpus(case, offline_user, client):
    from django.contrib.auth import get_user_model

    client.force_login(offline_user)
    owner = offline_user
    if case['id'] == 'foreign-entry':
        owner = get_user_model().objects.create_user(username='offline-corpus-foreign')
    topic = Topic.objects.create(owner=owner, text='corpus')
    entry = Entry.objects.create(topic=topic, title='Server note', body_markdown='server version')
    if 'server_version' in case:
        Entry.objects.filter(pk=entry.pk).update(version=case['server_version'])
    op_id = uuid.uuid5(uuid.NAMESPACE_URL, case['id'])
    op = {
        'client_op_id': str(op_id),
        'base_version': case.get('base_version', entry.version),
        'payload': {
            'kind': 'edit', 'entry_id': entry.pk,
            'title': f"Offline {case['id']}", 'body_markdown': f"Offline body {case['id']}",
        },
    }
    before = entry.body_markdown
    result = post(client, uuid.uuid5(uuid.NAMESPACE_URL, 'corpus-device'), op).json()['results'][0]
    if case.get('same_client_op_id'):
        replay = post(client, uuid.uuid5(uuid.NAMESPACE_URL, 'corpus-device'), op).json()['results'][0]
        assert replay == result
    entry.refresh_from_db()
    assert result['status'] == case['expected']
    assert int(entry.body_markdown != before) == case.get('original_changes', 0)
    copies = Entry.objects.filter(topic=topic).exclude(pk=entry.pk).count()
    assert copies == case.get('copies_after_replay', case.get('copies', 0))


