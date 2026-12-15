"""Phase 16 gate tests: the pure upload policy (``core.media``).

The plan's two media acceptance criteria live here -- "a disallowed type is
rejected" and "a 60 MB file is rejected, and raising ``media.max_upload_mb``
allows it with no code change" -- so this suite is the proof the operator-set
limits actually gate an upload. The policy is deterministic and ORM-free, so
every branch is cheap to exercise.

The read path that feeds the policy its two values is covered too
(``core.config.allowed_media_types`` / ``max_upload_bytes``), including the seam
that makes the acceptance criterion true: an operator edits one ``Setting`` row
and the verdict changes with no code change. A final test pins the seeded
``media.allowed_types`` row against ``core.media.DEFAULT_ALLOWED_TYPES`` so the
migration and the constant cannot drift.
"""

import hashlib
import io

import pytest
from django.core.cache import cache
from django.test import override_settings

from core import audit, config, media
from core.config import (
    MEDIA_ALLOWED_TYPES_KEY,
    MEDIA_MAX_UPLOAD_MB_KEY,
    allowed_media_types,
    max_upload_bytes,
)
from core.models import Setting
from core.values import ScopeType, ValueType

pytestmark = pytest.mark.django_db


def test_invalid_attachment_count_setting_falls_back_safely(monkeypatch):
    monkeypatch.setattr(config.settings, 'get', lambda key, default=None: 'not-an-integer')
    assert config.max_attachments_per_entry() == 20

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'core-media-tests',
    }
}

_MB = 1024 * 1024


@pytest.fixture(autouse=True)
def isolated_cache():
    """Run each test on a private in-process cache (the Setting rows are cached)."""
    with override_settings(CACHES=_CACHES):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture
def events():
    """Capture every audit event for the duration of one test."""
    captured = []
    audit.set_audit_hook(lambda action, fields: captured.append((action, fields)))
    yield captured
    audit.set_audit_hook(None)


def set_setting(key, value, value_type):
    """Write (or overwrite) the global row for ``key``."""
    Setting.objects.update_or_create(
        key=key,
        scope_type=ScopeType.GLOBAL,
        scope_id=None,
        defaults={'value': value, 'value_type': value_type},
    )


# --- normalize_content_type -------------------------------------------------


@pytest.mark.parametrize(
    'raw,expected',
    [
        ('image/png', 'image/png'),
        ('IMAGE/PNG', 'image/png'),
        ('  application/pdf  ', 'application/pdf'),
        ('text/plain; charset=utf-8', 'text/plain'),
        ('TEXT/PLAIN;CHARSET=UTF-8', 'text/plain'),
        (None, ''),
        ('', ''),
    ],
)
def test_normalize_content_type(raw, expected):
    assert media.normalize_content_type(raw) == expected


# --- normalized_allowed -----------------------------------------------------


def test_normalized_allowed_lowercases_and_strips_parameters():
    assert media.normalized_allowed(['IMAGE/PNG', 'text/plain; charset=utf-8']) == {
        'image/png',
        'text/plain',
    }


def test_normalized_allowed_honors_an_empty_list_as_allow_nothing():
    # Fail-closed: an operator who empties the list means "nothing", not "reset".
    assert media.normalized_allowed([]) == frozenset()


@pytest.mark.parametrize('bad', ['image/png', 42, None, {'a': 1}])
def test_normalized_allowed_rejects_a_non_list(bad):
    with pytest.raises(ValueError):
        media.normalized_allowed(bad)


@pytest.mark.parametrize('bad', [[''], ['image/png', ''], [123], ['image/png', None]])
def test_normalized_allowed_rejects_a_non_string_entry(bad):
    with pytest.raises(ValueError):
        media.normalized_allowed(bad)


# --- is_allowed_type --------------------------------------------------------


def test_is_allowed_type_normalizes_before_comparing():
    allowed = {'text/plain'}
    assert media.is_allowed_type('text/plain; charset=utf-8', allowed) is True
    assert media.is_allowed_type('application/x-sh', allowed) is False


# --- max_bytes --------------------------------------------------------------


def test_max_bytes_converts_whole_megabytes():
    assert media.max_bytes(10) == 10 * _MB
    assert media.max_bytes(60) == 60 * _MB


# --- check_upload -----------------------------------------------------------


def test_check_upload_passes_for_an_allowed_type_within_the_limit():
    media.check_upload('image/png', 1024, {'image/png'}, 10 * _MB)  # does not raise


def test_check_upload_rejects_a_disallowed_type():
    with pytest.raises(media.DisallowedType):
        media.check_upload('application/x-sh', 1024, {'image/png'}, 10 * _MB)


def test_check_upload_rejects_an_empty_content_type():
    with pytest.raises(media.DisallowedType):
        media.check_upload('', 1024, {'image/png'}, 10 * _MB)


def test_check_upload_rejects_a_file_over_the_limit():
    with pytest.raises(media.UploadTooLarge):
        media.check_upload('image/png', 10 * _MB + 1, {'image/png'}, 10 * _MB)


def test_check_upload_limit_is_inclusive():
    # A file exactly at the ceiling passes; one byte over is refused.
    media.check_upload('image/png', 10 * _MB, {'image/png'}, 10 * _MB)  # does not raise


def test_check_upload_reports_type_before_size():
    # A file that is both disallowed and oversized reports the more specific fault.
    with pytest.raises(media.DisallowedType):
        media.check_upload('application/x-sh', 99 * _MB, {'image/png'}, 10 * _MB)


# --- checksum ---------------------------------------------------------------


def test_checksum_matches_hashlib_and_rewinds_the_stream():
    payload = b'maarifa attachment bytes'
    stream = io.BytesIO(payload)
    digest = media.checksum(stream)
    assert digest == hashlib.sha256(payload).hexdigest()
    # The stream is rewound so the caller can still hand it to storage.
    assert stream.tell() == 0
    assert stream.read() == payload


# --- read path: allowed_media_types -----------------------------------------


def test_the_seeded_row_is_pinned_to_the_default_constant():
    # The seed migration and the in-code default must not drift.
    row = Setting.objects.get(
        key=MEDIA_ALLOWED_TYPES_KEY,
        scope_type=ScopeType.GLOBAL,
        scope_id__isnull=True,
    )
    assert media.normalized_allowed(row.value) == media.DEFAULT_ALLOWED_TYPES


def test_allowed_media_types_returns_the_seeded_default():
    assert allowed_media_types() == media.DEFAULT_ALLOWED_TYPES


def test_allowed_media_types_reflects_a_narrowed_row():
    set_setting(MEDIA_ALLOWED_TYPES_KEY, ['image/png'], ValueType.JSON)
    assert allowed_media_types() == frozenset({'image/png'})


def test_allowed_media_types_falls_back_to_the_default_when_the_row_is_absent():
    Setting.objects.filter(
        key=MEDIA_ALLOWED_TYPES_KEY, scope_type=ScopeType.GLOBAL
    ).delete()
    assert allowed_media_types() == media.DEFAULT_ALLOWED_TYPES


def test_allowed_media_types_audits_and_defaults_on_a_malformed_row(events):
    # A non-list value is a misconfiguration: audited, then the safe default.
    set_setting(MEDIA_ALLOWED_TYPES_KEY, 'image/png', ValueType.STR)
    assert allowed_media_types() == media.DEFAULT_ALLOWED_TYPES
    assert any(action == 'setting.read.invalid' for action, _ in events)


# --- read path: max_upload_bytes --------------------------------------------


def test_max_upload_bytes_reflects_the_seeded_row():
    assert max_upload_bytes() == 10 * _MB


def test_max_upload_bytes_reflects_a_raised_row():
    set_setting(MEDIA_MAX_UPLOAD_MB_KEY, 60, ValueType.INT)
    assert max_upload_bytes() == 60 * _MB


def test_max_upload_bytes_audits_and_defaults_on_a_malformed_row(events):
    # A non-numeric value reaches ``max_bytes`` and is rejected there.
    set_setting(MEDIA_MAX_UPLOAD_MB_KEY, 'ten', ValueType.STR)
    assert max_upload_bytes() == 10 * _MB
    assert any(action == 'setting.read.invalid' for action, _ in events)


# --- the acceptance seam: one Setting row decides the verdict ---------------


def test_raising_max_upload_mb_allows_a_sixty_megabyte_file_with_no_code_change():
    """The plan's acceptance criterion, driven purely through ``Setting``.

    With the seeded 10 MB ceiling a 60 MB file is refused; an operator editing
    ``media.max_upload_mb`` to 60 makes the identical call pass -- the policy and
    the code are untouched, only the row changed.
    """
    sixty_mb = 60 * _MB
    with pytest.raises(media.UploadTooLarge):
        media.check_upload('application/pdf', sixty_mb, allowed_media_types(), max_upload_bytes())

    set_setting(MEDIA_MAX_UPLOAD_MB_KEY, 60, ValueType.INT)

    media.check_upload('application/pdf', sixty_mb, allowed_media_types(), max_upload_bytes())
