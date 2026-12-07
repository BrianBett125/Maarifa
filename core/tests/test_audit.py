"""Phase 12 gate tests: the append-only audit trail and its wiring.

These pin the four behaviors the plan calls out -- one row per config change,
immutability, secret redaction, and request-id propagation -- plus the
login/logout wiring and the read-only admin.
"""

import pytest
from django.contrib import admin
from django.contrib.auth.models import User
from django.core.cache import cache
from django.http import HttpResponse
from django.test import Client, RequestFactory, override_settings

from core import audit
from core.config import settings
from core.middleware import RequestIDMiddleware
from core.models import AuditRecord, AuditRecordImmutable, Setting
from core.values import ScopeType, ValueType

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'core-audit-tests',
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    """The config engine caches in Redis; keep these tests on a private cache."""
    with override_settings(CACHES=_CACHES):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture(autouse=True)
def real_sink():
    """Guarantee the persisting sink is the one under test.

    Every other core suite leaves ``set_audit_hook(None)`` behind, which restores
    the persisting sink; this fixture makes that explicit and restores it again
    on the way out so test order cannot leak a capture hook into these.
    """
    audit.set_audit_hook(None)
    yield
    audit.set_audit_hook(None)


def make_setting(key, value, *, value_type=ValueType.STR, is_secret=False):
    setting = Setting(key=key, value_type=value_type, scope_type=ScopeType.GLOBAL)
    setting.is_secret = is_secret
    setting.set_plain_value(value)
    setting.save()
    return setting


# --- Write-on-config-change -------------------------------------------------


def test_a_config_write_records_exactly_one_row():
    make_setting('test.audit.key', 20, value_type=ValueType.INT)

    rows = list(AuditRecord.objects.all())
    assert len(rows) == 1
    row = rows[0]
    assert row.action == 'setting.write'
    assert row.target == 'test.audit.key'
    assert row.after == {
        'key': 'test.audit.key',
        'scope': 'global',
        'is_secret': False,
    }
    assert row.before is None


def test_a_config_delete_records_the_row_that_was_removed():
    make_setting('test.audit.key', 20, value_type=ValueType.INT)
    Setting.objects.get(key='test.audit.key').delete()

    deleted = AuditRecord.objects.get(action='setting.delete')
    assert deleted.target == 'test.audit.key'
    assert deleted.before == {
        'key': 'test.audit.key',
        'scope': 'global',
        'is_secret': False,
    }
    assert deleted.after is None


def test_a_rejected_read_is_recorded():
    # A row whose stored value does not match its declared type: the read is
    # audited and degrades to the default.
    make_setting('test.audit.key', {'not': 'an int'}, value_type=ValueType.INT)
    assert settings.get('test.audit.key', default=7) == 7

    assert AuditRecord.objects.filter(action='setting.read.invalid').count() == 1


# --- Immutability -----------------------------------------------------------


def test_an_existing_row_cannot_be_saved_again():
    make_setting('test.audit.key', 20, value_type=ValueType.INT)
    row = AuditRecord.objects.get()

    row.target = 'tampered'
    with pytest.raises(AuditRecordImmutable):
        row.save()


def test_a_row_cannot_be_deleted():
    make_setting('test.audit.key', 20, value_type=ValueType.INT)
    row = AuditRecord.objects.get()

    with pytest.raises(AuditRecordImmutable):
        row.delete()
    assert AuditRecord.objects.count() == 1


def test_any_bulk_update_is_refused():
    make_setting('test.audit.key', 20, value_type=ValueType.INT)

    with pytest.raises(AuditRecordImmutable):
        AuditRecord.objects.all().update(target='tampered')
    assert AuditRecord.objects.get().target == 'test.audit.key'


def test_any_bulk_delete_is_refused():
    make_setting('test.audit.key', 20, value_type=ValueType.INT)

    with pytest.raises(AuditRecordImmutable):
        AuditRecord.objects.all().delete()
    assert AuditRecord.objects.count() == 1


# --- Redaction --------------------------------------------------------------


def test_a_secret_plaintext_never_lands_in_an_audit_row():
    make_setting('mail.password', 'top-secret-xyz', is_secret=True)

    row = AuditRecord.objects.get(action='setting.write')
    assert 'top-secret-xyz' not in repr(row.before)
    assert 'top-secret-xyz' not in repr(row.after)
    # The row still shows that a secret was touched, without its value.
    assert row.after['is_secret'] is True


# --- Request-id propagation -------------------------------------------------


def test_the_middleware_echoes_an_inbound_request_id_onto_the_rows():
    user = User.objects.create_user('alice', password='x')
    factory = RequestFactory()
    request = factory.get('/', HTTP_X_REQUEST_ID='trace-123')
    request.user = user

    def view(_request):
        make_setting('test.audit.key', 20, value_type=ValueType.INT)
        return HttpResponse('ok')

    response = RequestIDMiddleware(view)(request)

    assert response['X-Request-ID'] == 'trace-123'
    row = AuditRecord.objects.get(action='setting.write')
    assert row.request_id == 'trace-123'
    assert row.actor == user


def test_the_middleware_generates_an_id_when_none_is_sent():
    factory = RequestFactory()
    request = factory.get('/')

    response = RequestIDMiddleware(lambda _request: HttpResponse('ok'))(request)

    request_id = response['X-Request-ID']
    assert len(request_id) == 32  # uuid4().hex
    assert request_id.isalnum()


def test_the_request_context_is_unbound_after_the_response():
    factory = RequestFactory()
    request = factory.get('/', HTTP_X_REQUEST_ID='trace-456')

    RequestIDMiddleware(lambda _request: HttpResponse('ok'))(request)

    # Nothing leaks into the next request handled on this context.
    assert audit.current_request_id() == ''
    assert audit.current_actor() is None


def test_a_header_value_is_sanitised_before_it_is_stored():
    factory = RequestFactory()
    request = factory.get('/', HTTP_X_REQUEST_ID='bad\nvalue\x00')
    request.user = User.objects.create_user('bob', password='x')

    def view(_request):
        make_setting('test.audit.key', 20, value_type=ValueType.INT)
        return HttpResponse('ok')

    response = RequestIDMiddleware(view)(request)

    assert response['X-Request-ID'] == 'badvalue'
    assert AuditRecord.objects.get(action='setting.write').request_id == 'badvalue'


# --- Auth wiring ------------------------------------------------------------


def test_login_and_logout_leave_a_row_each():
    user = User.objects.create_user('carol', password='s3cret-pass')
    client = Client()

    assert client.login(username='carol', password='s3cret-pass') is True
    assert AuditRecord.objects.filter(action='auth.login', actor=user).count() == 1

    client.logout()
    assert AuditRecord.objects.filter(action='auth.logout', actor=user).count() == 1


# --- Admin ------------------------------------------------------------------


def test_the_audit_admin_is_read_only():
    model_admin = admin.site._registry[AuditRecord]
    request = RequestFactory().get('/admin/')

    assert model_admin.has_add_permission(request) is False
    assert model_admin.has_change_permission(request) is False
    assert model_admin.has_delete_permission(request) is False
