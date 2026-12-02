"""Phase 7a gate tests: the ``Setting`` model's storage contract.

These pin the two properties Phase 7b relies on -- a value is validated against
its ``value_type``, and a key is unique within its scope -- plus the secret
handling that keeps a plaintext out of the database.
"""

import pytest
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import IntegrityError, transaction

from core.models import Setting
from core.values import ScopeType, ValueType

pytestmark = pytest.mark.django_db


def make_setting(**overrides):
    """A valid global ``Setting`` instance, not yet saved."""
    fields = {
        'key': 'test.answer',
        'value': 42,
        'value_type': ValueType.INT,
        'scope_type': ScopeType.GLOBAL,
        'scope_id': None,
    }
    fields.update(overrides)
    return Setting(**fields)


# --- Seeding ----------------------------------------------------------------


def test_initial_global_settings_are_seeded():
    seeded = {
        row.key: row
        for row in Setting.objects.filter(scope_type=ScopeType.GLOBAL)
    }
    assert set(seeded) >= {
        'media.max_upload_mb',
        'search.page_size',
        'search.snippet_length',
    }
    assert seeded['media.max_upload_mb'].value_type == ValueType.INT
    assert seeded['media.max_upload_mb'].value == 10
    assert seeded['search.page_size'].value == 20


# --- Display ----------------------------------------------------------------


def test_str_names_the_key_and_scope_but_never_the_value():
    secret = make_setting(
        key='test.token', value='hunter2', value_type=ValueType.STR
    )
    assert 'test.token' in str(secret)
    assert 'global' in str(secret)
    assert 'hunter2' not in str(secret)


def test_scope_label():
    assert make_setting(scope_type=ScopeType.GLOBAL).scope_label() == 'global'
    assert (
        make_setting(scope_type=ScopeType.USER, scope_id=7).scope_label() == 'user:7'
    )


# --- Type validation --------------------------------------------------------

@pytest.mark.parametrize(
    'value_type, good, bad',
    [
        (ValueType.STR, 'hello', 5),
        (ValueType.INT, 5, 'not-an-int'),
        (ValueType.FLOAT, 1.5, 'x'),
        (ValueType.BOOL, True, 'maybe'),
        (ValueType.JSON, {'a': [1, 2]}, object()),
        (ValueType.DURATION, '5m', 'soon'),
        (ValueType.CRON, '0 3 * * *', 'not a cron'),
    ],
)
def test_value_is_validated_against_its_type(value_type, good, bad):
    make_setting(value=good, value_type=value_type).full_clean()

    with pytest.raises(ValidationError) as excinfo:
        make_setting(value=bad, value_type=value_type).full_clean()
    assert 'value' in excinfo.value.message_dict


def test_a_bool_is_not_accepted_as_an_int():
    # ``bool`` is a subclass of ``int`` in Python; the normaliser must reject it
    # explicitly or a flag could silently masquerade as a count.
    with pytest.raises(ValidationError):
        make_setting(value=True, value_type=ValueType.INT).full_clean()


@pytest.mark.parametrize('value', [10, 10.0, '10'])
def test_int_accepts_the_obvious_coercions(value):
    assert make_setting(value=value, value_type=ValueType.INT).resolved_value() == 10


# --- Key validation ---------------------------------------------------------

@pytest.mark.parametrize('key', ['Media.Max', 'no spaces', 'trailing.', '.leading', ''])
def test_bad_keys_are_rejected(key):
    with pytest.raises(ValidationError) as excinfo:
        make_setting(key=key).full_clean()
    assert 'key' in excinfo.value.message_dict


@pytest.mark.parametrize('key', ['search.page_limit', 'media-max-upload', 'a_b', 'x1'])
def test_good_keys_are_accepted(key):
    make_setting(key=key).full_clean()


# --- Scope consistency ------------------------------------------------------

def test_global_row_must_not_have_a_scope_id():
    with pytest.raises(ValidationError) as excinfo:
        make_setting(scope_type=ScopeType.GLOBAL, scope_id=7).full_clean()
    assert 'scope_id' in excinfo.value.message_dict


@pytest.mark.parametrize('scope_type', [ScopeType.USER, ScopeType.SPACE])
def test_scoped_row_requires_a_scope_id(scope_type):
    with pytest.raises(ValidationError) as excinfo:
        make_setting(scope_type=scope_type, scope_id=None).full_clean()
    assert 'scope_id' in excinfo.value.message_dict


# --- Uniqueness -------------------------------------------------------------

def test_global_key_is_unique():
    make_setting(key='test.unique').save()
    with pytest.raises(ValidationError):
        make_setting(key='test.unique').full_clean()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_setting(key='test.unique').save()


def test_scoped_key_is_unique_per_object():
    make_setting(key='test.uniq', scope_type=ScopeType.USER, scope_id=1).save()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_setting(key='test.uniq', scope_type=ScopeType.USER, scope_id=1).save()
    # A different object is a different scope, so the same key is allowed.
    make_setting(key='test.uniq', scope_type=ScopeType.USER, scope_id=2).save()


def test_same_key_may_exist_across_scopes():
    make_setting(key='test.across', scope_type=ScopeType.GLOBAL).save()
    make_setting(key='test.across', scope_type=ScopeType.USER, scope_id=1).save()
    assert Setting.objects.filter(key='test.across').count() == 2


# --- Secrets ----------------------------------------------------------------

def test_secret_is_encrypted_at_rest_and_decrypts_to_the_plaintext():
    setting = make_setting(
        key='test.secret', value_type=ValueType.STR, is_secret=True
    )
    setting.set_plain_value('s3cr3t-value')
    setting.full_clean()
    setting.save()

    stored = Setting.objects.get(key='test.secret')
    assert stored.value != 's3cr3t-value'
    assert 's3cr3t-value' not in str(stored.value)
    assert stored.get_plain_value() == 's3cr3t-value'


def test_secret_without_encryption_key_fails_loudly(settings):
    settings.SETTINGS_ENCRYPTION_KEY = None
    setting = make_setting(key='test.secret2', value_type=ValueType.STR, is_secret=True)
    with pytest.raises(ImproperlyConfigured):
        setting.set_plain_value('anything')


def test_non_secret_round_trips_without_encryption_key(settings):
    settings.SETTINGS_ENCRYPTION_KEY = None
    setting = make_setting(key='test.plain', value=5, value_type=ValueType.INT)
    setting.full_clean()
    setting.save()
    assert Setting.objects.get(key='test.plain').resolved_value() == 5
