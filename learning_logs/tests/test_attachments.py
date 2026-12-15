"""Phase 16 gate tests: entry attachments (upload, list, download, delete).

The plan's Phase 16 acceptance criteria drive this suite:

* a disallowed type is rejected and nothing is stored;
* a file over ``media.max_upload_mb`` is rejected, and raising that ``Setting``
  allows it with no code change;
* only the owner can attach to, read, or delete an attachment -- a cross-user id
  404s and writes nothing;
* the upload -> list -> download round-trip returns the original bytes.

The ``attachments`` flag (seeded off in Phase 8) gates the whole capability: with
it off every route 404s and the topic page draws no upload form, so the feature
ships dark and an operator turns it on from the admin.
"""

import base64
import io
import os
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image

from core.models import FeatureFlag, Setting
from core.values import ScopeType, ValueType
from learning_logs.models import Attachment, Entry, Topic
from learning_logs.views import ATTACHMENTS_FLAG

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'learning-logs-attachments-tests',
    }
}

_MB = 1024 * 1024
_PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/bXcAAAAASUVORK5CYII=')


@pytest.fixture(autouse=True)
def isolated_cache():
    """Private in-process cache (the flag row and the Setting rows are cached)."""
    with override_settings(CACHES=_CACHES):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture(autouse=True)
def media_root(tmp_path):
    """Write uploads into a throwaway directory, never the project's ``media/``."""
    storages = {
        'default': {
            'BACKEND': 'django.core.files.storage.FileSystemStorage',
            'OPTIONS': {'location': str(tmp_path), 'base_url': '/media/'},
        },
        'staticfiles': settings.STORAGES['staticfiles'],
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
    return Topic.objects.create(text='Chess', owner=user)


@pytest.fixture
def other_topic(other_user):
    return Topic.objects.create(text='Rockets', owner=other_user)


@pytest.fixture
def entry(topic):
    return Entry.objects.create(topic=topic, body_markdown='Notes.')


def enable_attachments():
    """Turn the ``attachments`` flag on for everyone (master switch, empty rollout)."""
    FeatureFlag.objects.update_or_create(
        key=ATTACHMENTS_FLAG, defaults={'enabled': True, 'rollout': {}}
    )


def set_max_upload_mb(megabytes):
    Setting.objects.update_or_create(
        key='media.max_upload_mb',
        scope_type=ScopeType.GLOBAL,
        scope_id=None,
        defaults={'value': megabytes, 'value_type': ValueType.INT},
    )


def set_max_per_entry(count):
    Setting.objects.update_or_create(
        key='media.max_per_entry', scope_type=ScopeType.GLOBAL, scope_id=None,
        defaults={'value': count, 'value_type': ValueType.INT},
    )


def upload(name='diagram.png', content=_PNG, content_type='image/png'):
    return SimpleUploadedFile(name, content, content_type=content_type)


# --- Routes -----------------------------------------------------------------


def test_attachment_route_names_resolve_to_their_paths():
    assert reverse('learning_logs:upload_attachment', args=[7]) == '/upload_attachment/7/'
    assert reverse('learning_logs:presign_attachment', args=[7]) == '/attachments/7/presign/'
    assert reverse('learning_logs:serve_attachment', args=[7]) == '/serve_attachment/7/'
    assert reverse('learning_logs:delete_attachment', args=[7]) == '/delete_attachment/7/'


@pytest.mark.parametrize(
    'name,method',
    [
        ('learning_logs:upload_attachment', 'post'),
        ('learning_logs:serve_attachment', 'get'),
        ('learning_logs:delete_attachment', 'get'),
    ],
)
def test_attachment_routes_require_login(client, name, method):
    response = getattr(client, method)(reverse(name, args=[1]))
    assert response.status_code == 302
    assert reverse('accounts:login') in response['Location']


# --- Flag off: the whole capability is dark ---------------------------------


def test_upload_404s_when_the_flag_is_off(client, user, entry):
    client.force_login(user)
    response = client.post(reverse('learning_logs:upload_attachment', args=[entry.id]), {'file': upload()})
    assert response.status_code == 404
    assert Attachment.objects.count() == 0


def test_upload_get_404s_when_the_flag_is_off(client, user, entry):
    # The flag gates every method: a GET to the upload route must 404 with the
    # flag off, not fall through to require_POST and leak the route as a 405.
    client.force_login(user)
    response = client.get(reverse('learning_logs:upload_attachment', args=[entry.id]))
    assert response.status_code == 404


def test_serve_404s_when_the_flag_is_off(client, user, entry):
    attachment = Attachment.objects.create(
        entry=entry, file=upload(), original_name='diagram.png',
        content_type='image/png', size=len(_PNG),
    )
    client.force_login(user)
    assert client.get(reverse('learning_logs:serve_attachment', args=[attachment.id])).status_code == 404


def test_delete_404s_when_the_flag_is_off(client, user, entry):
    attachment = Attachment.objects.create(
        entry=entry, file=upload(), original_name='diagram.png',
        content_type='image/png', size=len(_PNG),
    )
    client.force_login(user)
    assert client.get(reverse('learning_logs:delete_attachment', args=[attachment.id])).status_code == 404
    assert Attachment.objects.filter(pk=attachment.pk).exists()


def test_topic_page_hides_the_upload_form_when_the_flag_is_off(client, user, entry):
    client.force_login(user)
    html = client.get(reverse('learning_logs:topic', args=[entry.topic_id])).content.decode()
    assert 'Attach a file' not in html
    assert reverse('learning_logs:upload_attachment', args=[entry.id]) not in html


def test_topic_page_shows_the_upload_form_when_the_flag_is_on(client, user, entry):
    enable_attachments()
    client.force_login(user)
    html = client.get(reverse('learning_logs:topic', args=[entry.topic_id])).content.decode()
    assert 'Attach a file' in html
    assert reverse('learning_logs:upload_attachment', args=[entry.id]) in html
    assert 'multipart/form-data' in html
    assert 'accept="application/msword,application/pdf' in html
    assert 'Maximum size: 10.0' in html


def test_upload_control_reflects_operator_media_settings(client, user, entry):
    enable_attachments()
    Setting.objects.update_or_create(
        key='media.allowed_types',
        scope_type=ScopeType.GLOBAL,
        scope_id=None,
        defaults={'value': ['image/png'], 'value_type': ValueType.JSON},
    )
    set_max_upload_mb(2)
    cache.clear()
    client.force_login(user)

    html = client.get(
        reverse('learning_logs:topic', args=[entry.topic_id])
    ).content.decode()

    assert 'accept="image/png"' in html
    assert 'Allowed: image/png.' in html
    assert 'Maximum size: 2.0' in html
    assert 'application/pdf' not in html


def test_upload_policy_rejection_is_inline_and_accessibly_described(client, user, entry):
    enable_attachments()
    client.force_login(user)

    response = client.post(
        reverse('learning_logs:upload_attachment', args=[entry.id]),
        {'file': SimpleUploadedFile('notes.exe', b'not allowed', content_type='application/x-msdownload')},
    )

    assert response.status_code == 200
    html = response.content.decode()
    assert 'File not attached.' in html
    assert 'Files of type &#x27;application/x-msdownload&#x27; are not allowed.' in html
    assert 'role="alert"' in html
    assert 'aria-invalid="true"' in html
    assert 'aria-describedby="id_file-help id_file-error"' in html
    assert 'Maximum size: 10.0' in html
    assert not Attachment.objects.filter(entry=entry).exists()


# --- Upload is POST-only ----------------------------------------------------


def test_upload_route_rejects_get(client, user, entry):
    enable_attachments()
    client.force_login(user)
    response = client.get(reverse('learning_logs:upload_attachment', args=[entry.id]))
    assert response.status_code == 405


def test_direct_attachment_routes_are_owner_scoped(client, user, other_user, entry):
    enable_attachments()
    attachment = Attachment.objects.create(
        entry=entry, file=upload(), original_name='diagram.png',
        content_type='image/png', size=len(_PNG), status=Attachment.STATUS_PENDING,
    )
    client.force_login(other_user)
    assert client.post(reverse('learning_logs:presign_attachment', args=[entry.id]), {
        'name': 'x.png', 'content_type': 'image/png', 'size': len(_PNG),
    }).status_code == 404
    assert client.post(reverse('learning_logs:confirm_attachment', args=[attachment.id])).status_code == 404
    assert client.get(reverse('learning_logs:attachment_status', args=[attachment.id])).status_code == 404
    assert client.get(reverse('learning_logs:attachment_thumbnail', args=[attachment.id, 'small'])).status_code == 404


def test_upload_limit_is_enforced_for_multipart_and_presigned_requests(client, user, entry):
    enable_attachments()
    set_max_per_entry(0)
    client.force_login(user)
    fallback = client.post(reverse('learning_logs:upload_attachment', args=[entry.id]), {'file': upload()})
    storage = SimpleNamespace(bucket=SimpleNamespace())
    with patch('learning_logs.views.default_storage', storage):
        direct = client.post(reverse('learning_logs:presign_attachment', args=[entry.id]), {
            'name': 'diagram.png', 'content_type': 'image/png', 'size': len(_PNG),
        })
    assert fallback.status_code == 200
    assert 'attachment limit' in fallback.content.decode()
    assert direct.status_code == 400


def test_presign_rejects_bad_metadata_and_reports_storage_errors(client, user, entry):
    enable_attachments()
    client.force_login(user)
    local = client.post(reverse('learning_logs:presign_attachment', args=[entry.id]), {
        'name': 'bad.exe', 'content_type': 'application/x-msdownload', 'size': 10,
    })
    assert local.status_code == 503
    fake_client = Mock()
    fake_client.generate_presigned_url.side_effect = RuntimeError('S3 unavailable')
    storage = SimpleNamespace(bucket=SimpleNamespace(
        meta=SimpleNamespace(client=fake_client), bucket_name='private',
    ), bucket_name='private')
    with patch('learning_logs.views.default_storage', storage):
        invalid = client.post(reverse('learning_logs:presign_attachment', args=[entry.id]), {
            'name': 'bad.exe', 'content_type': 'application/x-msdownload', 'size': 10,
        })
        failed = client.post(reverse('learning_logs:presign_attachment', args=[entry.id]), {
            'name': 'diagram.png', 'content_type': 'image/png', 'size': len(_PNG),
        })
    assert invalid.status_code == 400
    assert failed.status_code == 503
    assert not Attachment.objects.filter(entry=entry).exists()


def test_confirm_reports_missing_or_mismatched_s3_objects(client, user, entry):
    enable_attachments()
    client.force_login(user)
    attachments = [Attachment.objects.create(
        entry=entry, file=upload(name=f'file-{index}.png'), original_name=f'file-{index}.png',
        content_type='image/png', size=len(_PNG), status=Attachment.STATUS_PENDING,
    ) for index in range(2)]
    missing_object = SimpleNamespace(load=Mock(side_effect=OSError('not uploaded')))
    mismatch_object = SimpleNamespace(load=Mock(), content_length=len(_PNG) + 1)
    objects = Mock(side_effect=[missing_object, mismatch_object])
    storage = SimpleNamespace(bucket=SimpleNamespace(Object=objects), delete=Mock())
    with patch('learning_logs.views.default_storage', storage):
        missing = client.post(reverse('learning_logs:confirm_attachment', args=[attachments[0].pk]))
        mismatched = client.post(reverse('learning_logs:confirm_attachment', args=[attachments[1].pk]))
    assert missing.status_code == 409
    assert mismatched.status_code == 400
    attachments[1].refresh_from_db()
    assert attachments[1].status == Attachment.STATUS_QUARANTINED
    assert attachments[1].scan_verdict == 'size_mismatch'
    storage.delete.assert_called_once_with(attachments[1].file.name)


def test_status_supports_htmx_and_thumbnail_missing_objects_return_404(client, user, entry):
    enable_attachments()
    attachment = Attachment.objects.create(
        entry=entry, file=upload(), original_name='diagram.png', content_type='image/png',
        size=len(_PNG), status=Attachment.STATUS_READY,
    )
    client.force_login(user)
    json_status = client.get(reverse('learning_logs:attachment_status', args=[attachment.pk]))
    htmx_status = client.get(reverse('learning_logs:attachment_status', args=[attachment.pk]),
                             HTTP_HX_REQUEST='true')
    no_thumbnail = client.get(reverse('learning_logs:attachment_thumbnail', args=[attachment.pk, 'small']))
    assert json_status.json()['status'] == Attachment.STATUS_READY
    assert htmx_status.status_code == 200
    assert f'attachment-{attachment.pk}' in htmx_status.content.decode()
    assert no_thumbnail.status_code == 404
    attachment.thumbnails = {'small': 'missing-thumbnail.jpg'}
    attachment.save(update_fields=['thumbnails'])
    assert client.get(reverse('learning_logs:attachment_thumbnail', args=[attachment.pk, 'small'])).status_code == 404


def test_scanner_handles_settled_rows_size_mismatch_and_invalid_images(entry):
    from learning_logs.tasks import scan_attachment

    settled = Attachment.objects.create(
        entry=entry, file=upload(), original_name='settled.png', content_type='image/png',
        size=len(_PNG), status=Attachment.STATUS_READY,
    )
    mismatch = Attachment.objects.create(
        entry=entry, file=upload(name='mismatch.png'), original_name='mismatch.png',
        content_type='image/png', size=len(_PNG) + 1, status=Attachment.STATUS_PENDING,
    )
    invalid = Attachment.objects.create(
        entry=entry, file=upload(name='invalid.png', content=b'\x89PNG\r\n\x1a\njunk'),
        original_name='invalid.png', content_type='image/png', size=12,
        status=Attachment.STATUS_PENDING,
    )
    assert scan_attachment.run(settled.pk) is None
    scan_attachment.run(mismatch.pk)
    scan_attachment.run(invalid.pk)
    mismatch.refresh_from_db()
    invalid.refresh_from_db()
    assert mismatch.status == Attachment.STATUS_QUARANTINED
    assert mismatch.scan_verdict == 'size_mismatch'
    assert invalid.status == Attachment.STATUS_REJECTED
    assert invalid.scan_verdict == 'invalid_image'


def test_scanner_handles_missing_rows_and_retries_unexpected_failures(monkeypatch):
    from learning_logs.tasks import scan_attachment

    missing = Mock()
    missing.get.side_effect = Attachment.DoesNotExist
    monkeypatch.setattr(Attachment.objects, 'select_related', Mock(return_value=missing))
    assert scan_attachment.run(987654) is None
    monkeypatch.setattr(Attachment.objects, 'select_related', Mock(side_effect=RuntimeError('database down')))
    retry = RuntimeError('retry requested')
    monkeypatch.setattr(scan_attachment, 'retry', Mock(side_effect=retry))
    with pytest.raises(RuntimeError, match='retry requested'):
        scan_attachment.run(987654)
    scan_attachment.retry.assert_called_once()


def test_s3_presign_and_confirm_validate_the_stored_size(client, user, entry):
    enable_attachments()
    client.force_login(user)
    client_object = Mock()
    client_object.generate_presigned_url.return_value = 'https://objects.invalid/upload'
    bucket = SimpleNamespace(meta=SimpleNamespace(client=client_object),
                             Object=Mock(return_value=SimpleNamespace(load=Mock(), content_length=len(_PNG))))
    storage = SimpleNamespace(bucket=bucket, bucket_name='private-bucket')
    with patch('learning_logs.views.default_storage', storage):
        response = client.post(reverse('learning_logs:presign_attachment', args=[entry.id]), {
            'name': 'diagram.png', 'content_type': 'image/png', 'size': len(_PNG),
        })
        assert response.status_code == 200
        payload = response.json()
        assert payload['url'] == 'https://objects.invalid/upload'
        assert payload['confirm_url'] == reverse('learning_logs:confirm_attachment', args=[payload['id']])
        with patch('learning_logs.views.transaction.on_commit') as on_commit:
            confirmed = client.post(payload['confirm_url'])
        assert confirmed.status_code == 202
        on_commit.assert_called_once()
        with patch('learning_logs.tasks.scan_attachment.delay') as queue_scan:
            on_commit.call_args.args[0]()
        queue_scan.assert_called_once_with(payload['id'])


def test_scanner_quarantines_an_executable_renamed_as_png(client, user, entry):
    enable_attachments()
    client.force_login(user)
    response = client.post(reverse('learning_logs:upload_attachment', args=[entry.id]), {
        'file': upload(content=b'MZ' + b'\0' * 100),
    })
    assert response.status_code == 302
    attachment = Attachment.objects.get(entry=entry)
    from learning_logs.tasks import scan_attachment
    scan_attachment.run(attachment.pk)
    attachment.refresh_from_db()
    assert attachment.status == Attachment.STATUS_QUARANTINED
    assert attachment.scan_verdict.startswith('mime_mismatch:')
    assert client.get(reverse('learning_logs:serve_attachment', args=[attachment.id])).status_code == 404


def test_scanner_removes_exif_metadata_from_the_original(client, user, entry):
    enable_attachments()
    client.force_login(user)
    exif = Image.Exif()
    exif[270] = 'private camera note'
    stream = io.BytesIO()
    Image.new('RGB', (2, 1), 'blue').save(stream, format='JPEG', exif=exif)
    response = client.post(reverse('learning_logs:upload_attachment', args=[entry.id]), {
        'file': upload(name='photo.jpg', content=stream.getvalue(), content_type='image/jpeg'),
    })
    assert response.status_code == 302
    attachment = Attachment.objects.get(entry=entry)
    from learning_logs.tasks import scan_attachment
    scan_attachment.run(attachment.pk)
    attachment.refresh_from_db()
    with attachment.file.open('rb') as stored:
        clean_image = Image.open(stored)
        assert not clean_image.getexif()
    assert attachment.width == 2
    assert attachment.height == 1


def test_same_owner_duplicate_reuses_the_scanned_object(client, user, entry):
    enable_attachments()
    client.force_login(user)
    for _ in range(2):
        assert client.post(reverse('learning_logs:upload_attachment', args=[entry.id]), {
            'file': upload(),
        }).status_code == 302
    from learning_logs.tasks import scan_attachment
    attachments = list(Attachment.objects.filter(entry=entry).order_by('id'))
    scan_attachment.run(attachments[0].pk)
    scan_attachment.run(attachments[1].pk)
    for attachment in attachments:
        attachment.refresh_from_db()
    assert attachments[0].file.name == attachments[1].file.name
    assert 'duplicate object reused' in attachments[1].scan_verdict


def test_orphan_sweep_removes_pending_rows_older_than_24_hours(entry):
    from datetime import timedelta
    from django.utils import timezone
    from learning_logs.tasks import sweep_pending_attachments

    attachment = Attachment.objects.create(
        entry=entry, file=upload(), original_name='abandoned.png',
        content_type='image/png', size=len(_PNG), status=Attachment.STATUS_PENDING,
    )
    path = attachment.file.path
    Attachment.objects.filter(pk=attachment.pk).update(uploaded_at=timezone.now() - timedelta(hours=25))
    assert sweep_pending_attachments.run() == 1
    assert not Attachment.objects.filter(pk=attachment.pk).exists()
    assert not os.path.exists(path)


# --- Round trip: upload, list, download -------------------------------------


def test_owner_uploads_then_sees_and_downloads_the_file(client, user, entry):
    enable_attachments()
    client.force_login(user)

    response = client.post(
        reverse('learning_logs:upload_attachment', args=[entry.id]), {'file': upload()}
    )
    assert response.status_code == 302
    assert response['Location'] == reverse('learning_logs:topic', args=[entry.topic_id])

    attachment = Attachment.objects.get(entry=entry)
    assert attachment.original_name == 'diagram.png'
    assert attachment.content_type == 'image/png'
    assert attachment.size == len(_PNG)
    assert attachment.status == Attachment.STATUS_PENDING
    from learning_logs.tasks import scan_attachment
    scan_attachment.run(attachment.pk)
    attachment.refresh_from_db()
    assert attachment.status == Attachment.STATUS_READY
    assert attachment.checksum
    assert attachment.thumbnails['small']

    # The topic page lists it with a link to the download route.
    html = client.get(reverse('learning_logs:topic', args=[entry.topic_id])).content.decode()
    assert 'diagram.png' in html
    assert reverse('learning_logs:serve_attachment', args=[attachment.id]) in html

    # Download returns the original bytes with the recorded type and name.
    download = client.get(reverse('learning_logs:serve_attachment', args=[attachment.id]))
    assert download.status_code == 200
    assert b''.join(download.streaming_content).startswith(b'\x89PNG')
    assert download['Content-Type'] == 'image/png'
    assert 'attachment;' in download['Content-Disposition']
    assert 'diagram.png' in download['Content-Disposition']
    thumbnail = client.get(reverse('learning_logs:attachment_thumbnail', args=[attachment.id, 'small']))
    assert thumbnail.status_code == 200
    assert thumbnail['Content-Type'] == 'image/jpeg'
    assert thumbnail['X-Content-Type-Options'] == 'nosniff'


def test_serve_404s_when_the_stored_bytes_are_gone(client, user, entry):
    # Storage drift (an out-of-band deletion) must 404, not 500, on read.
    enable_attachments()
    attachment = Attachment.objects.create(
        entry=entry, file=upload(), original_name='diagram.png',
        content_type='image/png', size=len(_PNG),
    )
    attachment.file.storage.delete(attachment.file.name)
    client.force_login(user)
    response = client.get(reverse('learning_logs:serve_attachment', args=[attachment.id]))
    assert response.status_code == 404


def test_the_stored_name_is_not_the_uploaded_name(client, user, entry):
    # The user's name is kept only for display; the stored path is a UUID, so a
    # crafted filename can never reach the storage backend as a path.
    enable_attachments()
    client.force_login(user)
    client.post(
        reverse('learning_logs:upload_attachment', args=[entry.id]),
        {'file': upload(name='../evil.png')},
    )
    attachment = Attachment.objects.get(entry=entry)
    assert attachment.file.name.startswith(f'attachments/{entry.id}/')
    assert attachment.file.name.endswith('.png')
    assert 'evil' not in attachment.file.name
    assert attachment.original_name == 'evil.png'


# --- Policy enforcement through the view ------------------------------------


def test_disallowed_type_is_rejected_and_nothing_is_stored(client, user, entry):
    enable_attachments()
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:upload_attachment', args=[entry.id]),
        {'file': upload(name='malware.exe', content=b'MZ', content_type='application/x-msdownload')},
    )
    # The topic page re-renders with the error inline; no row, no bytes.
    assert response.status_code == 200
    html = response.content.decode()
    assert 'not allowed' in html
    assert 'application/x-msdownload' in html
    assert Attachment.objects.count() == 0


def test_oversized_file_is_rejected(client, user, entry):
    enable_attachments()
    set_max_upload_mb(1)
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:upload_attachment', args=[entry.id]),
        {'file': upload(name='big.png', content=b'\x00' * (2 * _MB))},
    )
    assert response.status_code == 200
    assert 'the limit is' in response.content.decode()
    assert Attachment.objects.count() == 0


def test_raising_max_upload_mb_allows_the_same_file_with_no_code_change(client, user, entry):
    """The acceptance criterion, end to end through the upload view.

    With the ceiling at 1 MB a 2 MB upload is refused; editing the
    ``media.max_upload_mb`` row to 3 lets the identical request through. No code
    changed -- only the operator-set row.
    """
    enable_attachments()
    set_max_upload_mb(1)
    client.force_login(user)
    url = reverse('learning_logs:upload_attachment', args=[entry.id])

    refused = client.post(url, {'file': upload(name='big.png', content=b'\x00' * (2 * _MB))})
    assert refused.status_code == 200
    assert Attachment.objects.count() == 0

    set_max_upload_mb(3)
    accepted = client.post(url, {'file': upload(name='big.png', content=b'\x00' * (2 * _MB))})
    assert accepted.status_code == 302
    assert Attachment.objects.get(entry=entry).original_name == 'big.png'


# --- Owner scoping ----------------------------------------------------------


def test_user_cannot_upload_to_another_users_entry(client, user, other_topic):
    enable_attachments()
    other_entry = Entry.objects.create(topic=other_topic, body_markdown='Bob secret.')
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:upload_attachment', args=[other_entry.id]), {'file': upload()}
    )
    assert response.status_code == 404
    assert Attachment.objects.count() == 0
    assert other_entry.attachments.count() == 0


def test_user_cannot_download_another_users_attachment(client, user, other_topic):
    enable_attachments()
    other_entry = Entry.objects.create(topic=other_topic, body_markdown='Bob secret.')
    attachment = Attachment.objects.create(
        entry=other_entry, file=upload(), original_name='diagram.png',
        content_type='image/png', size=len(_PNG),
    )
    client.force_login(user)
    response = client.get(reverse('learning_logs:serve_attachment', args=[attachment.id]))
    assert response.status_code == 404


def test_user_cannot_delete_another_users_attachment(client, user, other_topic):
    enable_attachments()
    other_entry = Entry.objects.create(topic=other_topic, body_markdown='Bob secret.')
    attachment = Attachment.objects.create(
        entry=other_entry, file=upload(), original_name='diagram.png',
        content_type='image/png', size=len(_PNG),
    )
    client.force_login(user)
    response = client.get(reverse('learning_logs:delete_attachment', args=[attachment.id]))
    assert response.status_code == 404
    assert Attachment.objects.filter(pk=attachment.pk).exists()


def test_upload_to_an_unknown_entry_returns_404_not_500(client, user):
    enable_attachments()
    client.force_login(user)
    response = client.post(reverse('learning_logs:upload_attachment', args=[999999]), {'file': upload()})
    assert response.status_code == 404


# --- Delete -----------------------------------------------------------------


def test_delete_confirmation_page_performs_no_write(client, user, entry):
    enable_attachments()
    attachment = Attachment.objects.create(
        entry=entry, file=upload(), original_name='diagram.png',
        content_type='image/png', size=len(_PNG),
    )
    client.force_login(user)
    response = client.get(reverse('learning_logs:delete_attachment', args=[attachment.id]))
    html = response.content.decode()
    assert response.status_code == 200
    assert 'diagram.png' in html
    assert 'csrfmiddlewaretoken' in html
    assert Attachment.objects.filter(pk=attachment.pk).exists()


def test_delete_post_removes_the_row_and_the_file(client, user, entry):
    enable_attachments()
    attachment = Attachment.objects.create(
        entry=entry, file=upload(), original_name='diagram.png',
        content_type='image/png', size=len(_PNG),
    )
    stored_name = attachment.file.name
    storage = attachment.file.storage
    client.force_login(user)
    response = client.post(reverse('learning_logs:delete_attachment', args=[attachment.id]))
    assert response.status_code == 302
    assert response['Location'] == reverse('learning_logs:topic', args=[entry.topic_id])
    assert not Attachment.objects.filter(pk=attachment.pk).exists()
    # The bytes are gone too, not merely orphaned.
    assert not storage.exists(stored_name)
