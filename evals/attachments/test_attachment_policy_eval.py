"""Phase 16 eval: the media verdict follows the operator's ``Setting``, composed.

Where the gate tests sample specific uploads, this lane measures the property
that makes the feature configurable: for a matrix of ``media.allowed_types`` and
``media.max_upload_mb`` values, the verdict the composed system (``core.config``
read path + ``core.media`` policy) reaches for a given ``(content_type, size)``
is the one the operator's configuration implies -- with no code change between
cases. It also round-trips one file of each default-allowed type through the
upload view and real storage, so "images, PDFs, and documents attach" is checked
for the whole curated list rather than one sample.

Deterministic and free (no model call), so it runs in the normal suite.

Run just this lane:

    .venv/bin/python -m pytest evals/attachments -m eval
"""

import pytest
import io
import zipfile
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse
from PIL import Image
from core.rbac import assign_owner_role

from core import media
from core.config import allowed_media_types, max_upload_bytes
from core.models import FeatureFlag, Setting
from core.values import ScopeType, ValueType
from learning_logs.models import Attachment, Entry, Topic
from learning_logs.views import ATTACHMENTS_FLAG

pytestmark = [pytest.mark.django_db, pytest.mark.eval]

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'attachments-policy-eval',
    }
}

_MB = 1024 * 1024
_DEFAULT_ALLOWED = sorted(media.DEFAULT_ALLOWED_TYPES)

# (case, allowed_types_row, max_mb_row, content_type, size_bytes, verdict)
# verdict: 'allow' | 'type' (DisallowedType) | 'size' (UploadTooLarge)
POLICY_MATRIX = [
    ('default png within limit', _DEFAULT_ALLOWED, 10, 'image/png', 1 * _MB, 'allow'),
    ('pdf at the exact ceiling', _DEFAULT_ALLOWED, 10, 'application/pdf', 10 * _MB, 'allow'),
    ('one byte over the ceiling', _DEFAULT_ALLOWED, 10, 'application/pdf', 10 * _MB + 1, 'size'),
    ('type with a charset parameter', _DEFAULT_ALLOWED, 10, 'text/plain; charset=utf-8', 2048, 'allow'),
    ('executable rejected', _DEFAULT_ALLOWED, 10, 'application/x-msdownload', 1024, 'type'),
    ('narrowed list rejects a png', ['application/pdf'], 10, 'image/png', 1024, 'type'),
    ('narrowed list allows a pdf', ['application/pdf'], 10, 'application/pdf', 1024, 'allow'),
    ('empty list allows nothing', [], 10, 'image/png', 1024, 'type'),
    ('raised ceiling allows 60 MB', _DEFAULT_ALLOWED, 60, 'application/pdf', 60 * _MB, 'allow'),
    ('lowered ceiling rejects 5 MB', _DEFAULT_ALLOWED, 1, 'image/jpeg', 5 * _MB, 'size'),
    ('case-insensitive type', _DEFAULT_ALLOWED, 10, 'IMAGE/PNG', 1024, 'allow'),
]

_EXPECTED_EXCEPTION = {
    'allow': None,
    'type': media.DisallowedType,
    'size': media.UploadTooLarge,
}


@pytest.fixture(autouse=True)
def isolated_cache():
    with override_settings(CACHES=_CACHES):
        cache.clear()
        yield
        cache.clear()


def _set_row(key, value, value_type):
    Setting.objects.update_or_create(
        key=key,
        scope_type=ScopeType.GLOBAL,
        scope_id=None,
        defaults={'value': value, 'value_type': value_type},
    )


@pytest.mark.parametrize(
    'label,allowed,max_mb,content_type,size,verdict',
    POLICY_MATRIX,
    ids=[case[0] for case in POLICY_MATRIX],
)
def test_the_verdict_follows_the_configured_policy(
    label, allowed, max_mb, content_type, size, verdict
):
    _set_row('media.allowed_types', allowed, ValueType.JSON)
    _set_row('media.max_upload_mb', max_mb, ValueType.INT)

    expected = _EXPECTED_EXCEPTION[verdict]
    resolved = dict(
        content_type=content_type,
        size=size,
        allowed_types=allowed_media_types(),
        max_size_bytes=max_upload_bytes(),
    )
    if expected is None:
        media.check_upload(**resolved)  # must not raise
    else:
        with pytest.raises(expected):
            media.check_upload(**resolved)


# --- Round trip: every default-allowed type attaches and downloads ----------

def _image(format):
    stream = io.BytesIO()
    Image.new('RGB', (1, 1), 'red').save(stream, format=format)
    return stream.getvalue()


def _odt():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        archive.writestr('mimetype', 'application/vnd.oasis.opendocument.text', compress_type=zipfile.ZIP_STORED)
        archive.writestr('content.xml', '<document/>')
    return stream.getvalue()


def _docx():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', '<Types/>')
        archive.writestr('word/document.xml', '<document/>')
    return stream.getvalue()


_CORPUS = {
    'image/png': _image('PNG'),
    'image/jpeg': _image('JPEG'),
    'image/gif': _image('GIF'),
    'image/webp': _image('WEBP'),
    'application/pdf': b'%PDF-1.4\n%minimal accepted PDF signature\n',
    'text/plain': b'plain text\n',
    'text/markdown': b'# markdown\n',
    'application/msword': b'\xd0\xcf\x11\xe0' + b'\0' * 64,
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document': _docx(),
    'application/vnd.oasis.opendocument.text': _odt(),
}


@pytest.fixture
def owner(db, tmp_path):
    storages = {
        'default': {
            'BACKEND': 'django.core.files.storage.FileSystemStorage',
            'OPTIONS': {'location': str(tmp_path), 'base_url': '/media/'},
        },
        'staticfiles': settings.STORAGES['staticfiles'],
    }
    FeatureFlag.objects.update_or_create(
        key=ATTACHMENTS_FLAG, defaults={'enabled': True, 'rollout': {}}
    )
    user = User.objects.create_user(username='author', password='author-pass-123')
    assign_owner_role(user)
    topic = Topic.objects.create(text='Media', owner=user)
    entry = Entry.objects.create(topic=topic, body_markdown='Attach here.')
    with override_settings(STORAGES=storages):
        client = Client()
        client.force_login(user)
        yield client, entry


def test_the_default_allow_list_matches_the_seeded_row():
    # The eval's corpus is the curated list; prove the database agrees.
    assert allowed_media_types() == media.DEFAULT_ALLOWED_TYPES


@pytest.mark.parametrize('content_type', sorted(_CORPUS))
def test_each_default_allowed_type_round_trips(owner, content_type):
    client, entry = owner
    payload = _CORPUS[content_type]
    suffix = '.md' if content_type == 'text/markdown' else '.txt' if content_type == 'text/plain' else '.bin'
    uploaded = SimpleUploadedFile(f'file{suffix}', payload, content_type=content_type)

    response = client.post(
        reverse('learning_logs:upload_attachment', args=[entry.id]), {'file': uploaded}
    )
    assert response.status_code == 302, content_type

    attachment = Attachment.objects.get(entry=entry)
    assert attachment.content_type == content_type
    assert attachment.size == len(payload)

    from learning_logs.tasks import scan_attachment
    scan_attachment.run(attachment.pk)
    attachment.refresh_from_db()
    assert attachment.status == Attachment.STATUS_READY, attachment.scan_verdict

    download = client.get(reverse('learning_logs:serve_attachment', args=[attachment.id]))
    assert download.status_code == 200
    data = b''.join(download.streaming_content)
    if content_type.startswith('image/'):
        assert Image.open(io.BytesIO(data)).size == (1, 1)
    else:
        assert data == payload, content_type
