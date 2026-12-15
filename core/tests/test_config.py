"""Phase 7b gate tests: the typed, scoped, cached accessor.

These pin the four behaviors every later phase depends on -- precedence,
coercion, cache invalidation, and secret handling -- plus the redaction rule the
plan calls out: a secret plaintext never reaches the audit sink or the logs.
"""

import logging

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings

from core import audit
from core.config import (
    ScopeRef,
    SettingNotConfigured,
    SettingValueError,
    settings,
)
from core.models import Setting
from core.values import ScopeType, ValueType

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'core-config-tests',
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    """Run each test on a private in-process cache.

    The project cache is Redis and is shared between runs; a config test that
    read a value another test left behind would be flaky. The accessor's cache
    is swapped for a per-test LocMemCache and cleared.
    """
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


def make_setting(
    key,
    value,
    *,
    value_type=ValueType.INT,
    scope_type=ScopeType.GLOBAL,
    scope_id=None,
    is_secret=False,
):
    """Persist a row without ``full_clean``, so a bad value can be stored too."""
    setting = Setting(
        key=key,
        value_type=value_type,
        scope_type=scope_type,
        scope_id=scope_id,
        is_secret=is_secret,
    )
    # Encrypts iff ``is_secret``, so this one call covers the plain and secret
    # shapes and always bypasses write-time validation.
    setting.set_plain_value(value)
    setting.save()
    return setting


# --- Typing -----------------------------------------------------------------


def test_reads_a_seeded_global_value_as_its_type():
    value = settings.get('search.page_size')
    assert value == 20
    assert isinstance(value, int)


def test_a_stored_string_is_coerced_to_the_declared_type():
    make_setting('test.text-int', '42', value_type=ValueType.INT)
    value = settings.get('test.text-int')
    assert value == 42
    assert isinstance(value, int)


def test_a_stored_yes_is_coerced_to_a_bool():
    make_setting('test.flag', 'yes', value_type=ValueType.BOOL)
    assert settings.get('test.flag') is True


def test_a_json_value_round_trips():
    make_setting('test.json', {'a': [1, 2]}, value_type=ValueType.JSON)
    assert settings.get('test.json') == {'a': [1, 2]}


# --- Missing keys -----------------------------------------------------------


def test_missing_key_returns_the_default():
    assert settings.get('nobody.home', default=5) == 5


def test_missing_key_without_default_raises():
    with pytest.raises(SettingNotConfigured):
        settings.get('nobody.home')


# --- Precedence -------------------------------------------------------------


def test_user_scope_beats_global():
    user = User.objects.create_user('alice', password='x')
    other = User.objects.create_user('bob', password='x')
    make_setting('test.pref', 1)
    make_setting('test.pref', 2, scope_type=ScopeType.USER, scope_id=user.pk)

    assert settings.get('test.pref', scope=user) == 2
    assert settings.get('test.pref', scope=other) == 1


def test_precedence_is_user_then_space_then_global():
    user = User.objects.create_user('alice', password='x')
    other = User.objects.create_user('bob', password='x')
    space = ScopeRef(ScopeType.SPACE, 7)
    make_setting('test.chain', 1)
    make_setting('test.chain', 2, scope_type=ScopeType.SPACE, scope_id=7)
    make_setting('test.chain', 3, scope_type=ScopeType.USER, scope_id=user.pk)

    assert settings.get('test.chain') == 1
    assert settings.get('test.chain', scope=space) == 2
    assert settings.get('test.chain', scope=[user, space]) == 3
    # A user with no row of their own falls through to their space, then global.
    assert settings.get('test.chain', scope=[other, space]) == 2
    assert settings.get('test.chain', scope=other) == 1


def test_a_space_instance_is_named_by_its_model_name():
    class Space:
        class _meta:
            model_name = 'space'

        pk = 5

    make_setting('test.spacescope', 4, scope_type=ScopeType.SPACE, scope_id=5)
    assert settings.get('test.spacescope', scope=Space()) == 4


def test_unknown_scope_object_is_rejected():
    with pytest.raises(TypeError):
        settings.get('test.x', scope=object())


def test_scope_ref_rejects_an_unknown_scope_type():
    with pytest.raises(ValueError):
        ScopeRef('galaxy', 1)


# --- Invalid stored values --------------------------------------------------


def test_bad_stored_value_falls_back_to_default_and_audits(events):
    make_setting('test.bad', {'not': 'an int'}, value_type=ValueType.INT)

    assert settings.get('test.bad', default=7) == 7
    invalid = [e for e in events if e[0] == 'setting.read.invalid']
    assert invalid and invalid[0][1]['key'] == 'test.bad'


def test_bad_stored_value_without_default_raises():
    make_setting('test.bad2', 'nope', value_type=ValueType.INT)
    with pytest.raises(SettingValueError):
        settings.get('test.bad2')


def test_a_broken_override_degrades_to_the_valid_global_row(events):
    user = User.objects.create_user('carol', password='x')
    make_setting('test.degrade', 5)  # the valid global row
    make_setting(
        'test.degrade',
        {'not': 'an int'},
        value_type=ValueType.INT,
        scope_type=ScopeType.USER,
        scope_id=user.pk,
    )

    # The user's row is unusable, so the read falls through to the global row
    # rather than failing -- and the bad row is still audited, once per scope.
    assert settings.get('test.degrade', scope=user) == 5
    invalid = [e for e in events if e[0] == 'setting.read.invalid']
    assert [e[1]['scope'] for e in invalid] == [f'{ScopeType.USER}:{user.pk}']
    assert invalid[0][1]['key'] == 'test.degrade'


# --- Caching and invalidation ----------------------------------------------


def test_a_read_is_cached(django_assert_num_queries):
    make_setting('test.cached', 11)
    settings.get('test.cached')  # warm the cache
    with django_assert_num_queries(0):
        assert settings.get('test.cached') == 11


def test_writing_a_row_is_visible_without_a_cache_flush():
    setting = make_setting('test.live', 1)
    assert settings.get('test.live') == 1

    setting.value = 2
    setting.save()

    assert settings.get('test.live') == 2


def test_renaming_a_row_clears_the_old_keys_cache():
    setting = make_setting('test.old', 1)
    assert settings.get('test.old') == 1  # caches the row under the old key

    setting.key = 'test.new'
    setting.save()

    # The old key has no row now, so it must read as missing rather than as the
    # stale pre-rename value, which would serve a changed setting for a full TTL.
    assert settings.get('test.old', default=None) is None
    assert settings.get('test.new') == 1


def test_creating_a_row_clears_a_cached_miss():
    assert settings.get('test.later', default=None) is None  # caches the miss

    make_setting('test.later', 9)

    assert settings.get('test.later') == 9


def test_deleting_a_row_makes_it_missing_again():
    setting = make_setting('test.gone', 3)
    assert settings.get('test.gone') == 3

    setting.delete()

    assert settings.get('test.gone', default=None) is None


# --- Secrets ----------------------------------------------------------------


def test_secret_value_round_trips_through_the_accessor():
    make_setting(
        'test.secret', 's3cr3t-value', value_type=ValueType.STR, is_secret=True
    )
    assert settings.get('test.secret') == 's3cr3t-value'


def test_secret_plaintext_never_reaches_the_audit_sink(events):
    make_setting(
        'test.secret2', 'top-secret-xyz', value_type=ValueType.STR, is_secret=True
    )
    assert settings.get('test.secret2') == 'top-secret-xyz'
    assert all('top-secret-xyz' not in repr(event) for event in events)


def test_secret_plaintext_and_token_never_appear_in_logs(caplog):
    with caplog.at_level(logging.DEBUG, logger='core.audit'):
        make_setting(
            'test.secret3', 'log-secret-abc', value_type=ValueType.STR, is_secret=True
        )
        token = Setting.objects.get(key='test.secret3').value
        assert settings.get('test.secret3') == 'log-secret-abc'

    assert 'log-secret-abc' not in caplog.text
    assert token not in caplog.text


def test_corrupt_secret_falls_back_to_default_and_audits(events):
    setting = Setting(
        key='test.broken',
        value_type=ValueType.STR,
        scope_type=ScopeType.GLOBAL,
        is_secret=True,
    )
    setting.value = 'not-a-fernet-token'  # store a non-token on purpose
    setting.save()

    assert settings.get('test.broken', default='fallback') == 'fallback'
    assert any(event[0] == 'setting.read.invalid' for event in events)


def test_a_missing_encryption_key_is_raised_not_swallowed():
    make_setting('test.nokey', 'x', value_type=ValueType.STR, is_secret=True)

    # A bad row degrades to a default, but a missing key is a deployment fault:
    # it must surface rather than be laundered into a silent fallback.
    with override_settings(SETTINGS_ENCRYPTION_KEY=None):
        with pytest.raises(ImproperlyConfigured):
            settings.get('test.nokey', default='fallback')


def test_g02_list_page_size_settings_are_seeded_and_typed():
    assert settings.get('ui.page_size') == 20
    assert settings.get('ui.page_size_max') == 100
