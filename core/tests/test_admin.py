"""Phase 7a gate tests: the ``Setting`` admin rejects a bad value at write time.

The admin is the operator's only way to change configuration, so it has to be
the place a typo is caught. These tests drive the real admin views rather than
the form class in isolation, so a regression in registration or wiring shows up
here too.
"""

import pytest
from django.contrib import admin
from django.contrib.auth.models import User
from django.urls import reverse

from core.admin import SettingAdmin
from core.models import Setting
from core.values import ScopeType, ValueType

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_user(db):
    return User.objects.create_superuser('root', 'root@example.com', 'root-pass-123')


@pytest.fixture
def admin_client(client, admin_user):
    client.force_login(admin_user)
    return client


def add_url():
    return reverse('admin:core_setting_add')


def change_url(setting):
    return reverse('admin:core_setting_change', args=[setting.pk])


# --- Registration -----------------------------------------------------------

def test_setting_is_registered_in_admin():
    assert Setting in admin.site._registry
    assert isinstance(admin.site._registry[Setting], SettingAdmin)


def test_add_and_change_pages_render(admin_client):
    setting = Setting.objects.get(key='search.page_size')
    assert admin_client.get(add_url()).status_code == 200
    assert admin_client.get(change_url(setting)).status_code == 200


# --- Write-time validation --------------------------------------------------

def _valid_payload(**overrides):
    payload = {
        'key': 'test.created',
        'value_type': ValueType.INT,
        'scope_type': ScopeType.GLOBAL,
        'scope_id': '',
        'value': '7',
        'description': 'from the admin',
    }
    payload.update(overrides)
    return payload


def test_admin_creates_a_valid_row(admin_client, admin_user):
    response = admin_client.post(add_url(), _valid_payload())
    assert response.status_code == 302
    created = Setting.objects.get(key='test.created')
    assert created.value == 7
    assert created.value_type == ValueType.INT
    # The editor is recorded automatically; it is not a form field.
    assert created.updated_by == admin_user


def test_admin_rejects_a_value_that_fails_its_type(admin_client):
    response = admin_client.post(add_url(), _valid_payload(value='not-a-number'))
    assert response.status_code == 200
    assert b'integer' in response.content
    assert not Setting.objects.filter(key='test.created').exists()


def test_admin_rejects_a_bad_key(admin_client):
    response = admin_client.post(add_url(), _valid_payload(key='Not A Slug'))
    assert response.status_code == 200
    assert not Setting.objects.filter(key='Not A Slug').exists()


def test_admin_rejects_a_scoped_row_without_a_scope_id(admin_client):
    response = admin_client.post(
        add_url(), _valid_payload(scope_type=ScopeType.USER, scope_id='')
    )
    assert response.status_code == 200
    assert not Setting.objects.filter(key='test.created').exists()


def test_admin_edits_an_existing_value(admin_client):
    setting = Setting.objects.get(key='search.page_size')
    response = admin_client.post(
        change_url(setting), _valid_payload(key='search.page_size', value='50')
    )
    assert response.status_code == 302
    setting.refresh_from_db()
    assert setting.value == 50


# --- Secrets in the admin ---------------------------------------------------

def _make_secret(plaintext, key='test.admin-secret'):
    setting = Setting(
        key=key,
        value_type=ValueType.STR,
        scope_type=ScopeType.GLOBAL,
        is_secret=True,
    )
    setting.set_plain_value(plaintext)
    setting.save()
    return setting


def test_secret_plaintext_is_never_echoed_in_the_change_form(admin_client):
    setting = _make_secret('top-secret-xyz')
    html = admin_client.get(change_url(setting)).content.decode()
    assert 'top-secret-xyz' not in html
    # Nor the stored token, which would leak the ciphertext the plaintext hashes to.
    assert setting.value not in html


def test_blank_secret_on_edit_keeps_the_existing_value(admin_client):
    setting = _make_secret('keep-me')
    response = admin_client.post(
        change_url(setting),
        _valid_payload(
            key='test.admin-secret',
            value_type=ValueType.STR,
            value='',
            is_secret='on',
        ),
    )
    assert response.status_code == 302
    setting.refresh_from_db()
    assert setting.get_plain_value() == 'keep-me'


def test_entering_a_new_secret_replaces_it(admin_client):
    setting = _make_secret('old-value')
    response = admin_client.post(
        change_url(setting),
        _valid_payload(
            key='test.admin-secret',
            value_type=ValueType.STR,
            value='new-value',
            is_secret='on',
        ),
    )
    assert response.status_code == 302
    setting.refresh_from_db()
    assert setting.get_plain_value() == 'new-value'


def test_secret_plaintext_is_never_shown_in_the_list(admin_client):
    _make_secret('list-secret-abc')
    html = admin_client.get(reverse('admin:core_setting_changelist')).content.decode()
    assert 'list-secret-abc' not in html
