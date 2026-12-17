"""Phase 8 gate tests: feature flags, from the pure decision to the admin.

A flag lets a feature ship dark and be turned on without a deploy, so the
properties that matter are pinned here: a rollout is validated at write time, the
per-user bucketing is deterministic across processes, the read path turns a flag
off for the right subject at the right time, and a write is visible with no cache
flush. The layout mirrors the engine it tests -- pure logic first, then the
accessor, then the model and admin.
"""

import hashlib
from datetime import datetime, timezone as dt_timezone

import pytest
from django.contrib import admin
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse

from core import audit, flags
from core.admin import FeatureFlagAdmin
from core.config import feature_enabled
from core.flags import evaluate, rollout_bucket, validate_rollout
from core.models import FeatureFlag

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'core-flags-tests',
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    """Run each test on a private in-process cache.

    The project cache is Redis and is shared between runs; a flag test that read
    a row another test left behind would be flaky. The accessor's cache is
    swapped for a per-test LocMemCache and cleared.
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


# A fixed instant inside most test windows, so window tests are not clock-bound.
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=dt_timezone.utc)


def ev(rollout, **kwargs):
    kwargs.setdefault('now', NOW)
    return evaluate(rollout, key='k', **kwargs)


# --- validate_rollout (write time) -----------------------------------------


@pytest.mark.parametrize(
    'rollout',
    [
        {},
        {'percentage': 0},
        {'percentage': 50},
        {'percentage': 100},
        {'percentage': 33.3},
        {'users': [1, 2]},
        {'spaces': [7]},
        {'roles': ['admin', 'tester']},
        {'not_before': '2026-01-01T00:00:00+00:00'},
        {'not_after': '2026-12-31T23:59:59Z'},
        {'not_before': '2026-01-01T00:00:00Z', 'not_after': '2026-06-01T00:00:00Z'},
        {'percentage': 10, 'users': [1], 'spaces': [2], 'roles': ['admin']},
    ],
)
def test_valid_rollouts_pass(rollout):
    validate_rollout(rollout)


@pytest.mark.parametrize(
    'rollout',
    [
        None,  # not storable: the column is a non-null JSON object
        [],
        5,
        'percentage',
        {'percentage': 101},
        {'percentage': -1},
        {'percentage': True},
        {'percentage': '50'},
        {'users': 5},
        {'users': ['a']},
        {'users': [True]},
        {'spaces': [1.5]},
        {'roles': 'admin'},
        {'roles': ['']},
        {'roles': [1]},
        {'not_before': 'soon'},
        {'not_before': '2026-01-01T00:00:00'},  # naive: no offset
        {'not_before': '2026-01-01'},  # a date with no time
        {'not_before': '2026-06-01T00:00:00Z', 'not_after': '2026-01-01T00:00:00Z'},
        {'percent': 50},  # unknown field
    ],
)
def test_invalid_rollouts_are_rejected(rollout):
    with pytest.raises(ValueError):
        validate_rollout(rollout)


# --- rollout_bucket (deterministic bucketing) ------------------------------


def test_bucket_is_in_range():
    assert all(0 <= rollout_bucket('bookmarks', uid) < 100 for uid in range(1, 200))


def test_bucket_is_stable_across_processes():
    # The exact literals guard the algorithm: ``hash()`` is salted per process
    # and would not reproduce these, so this fails if bucketing ever switches to
    # it. A rollout must not flip on every worker restart.
    assert rollout_bucket('bookmarks', 1) == 90
    assert rollout_bucket('bookmarks', 2) == 25
    assert rollout_bucket('x', 12345) == 54


def test_bucket_depends_on_the_flag_key():
    # Same user, different flags -> independent buckets, so turning one feature
    # on does not drag the user into every other rollout.
    assert rollout_bucket('attachments', 1) == 53
    assert rollout_bucket('attachments', 1) != rollout_bucket('bookmarks', 1)


def test_bucket_is_the_sha256_of_key_and_user():
    digest = hashlib.sha256(b'bookmarks:1').digest()
    assert rollout_bucket('bookmarks', 1) == int.from_bytes(digest[:8], 'big') % 100


def test_bucket_distribution_tracks_the_percentage():
    # A 50% rollout should include roughly half of a large population.
    included = sum(1 for uid in range(1, 2001) if rollout_bucket('x', uid) < 50)
    assert 900 <= included <= 1100


# --- evaluate (read time) ---------------------------------------------------


def test_empty_rollout_is_on_for_everyone():
    assert ev({}) is True
    assert ev(None) is True
    assert ev({}, user_id=1) is True


def test_percentage_100_is_on_and_0_is_off():
    assert ev({'percentage': 100}, user_id=1) is True
    assert ev({'percentage': 0}, user_id=1) is False


def test_percentage_is_deterministic_per_user():
    # bookmarks:2 -> bucket 25 (on at 50%); bookmarks:1 -> bucket 90 (off).
    rollout = {'percentage': 50}
    assert evaluate(rollout, key='bookmarks', user_id=2, now=NOW) is True
    assert evaluate(rollout, key='bookmarks', user_id=1, now=NOW) is False


def test_a_partial_rollout_is_off_for_an_anonymous_subject():
    assert ev({'percentage': 50}) is False


def test_user_allowlist_forces_the_flag_on():
    assert ev({'percentage': 0, 'users': [7]}, user_id=7) is True
    assert ev({'percentage': 0, 'users': [7]}, user_id=8) is False


def test_space_allowlist_forces_the_flag_on():
    assert ev({'percentage': 0, 'spaces': [3]}, space_id=3) is True
    assert ev({'percentage': 0, 'spaces': [3]}, space_id=4) is False


def test_role_targeting_matches_an_intersecting_role():
    assert ev({'percentage': 0, 'roles': ['admin']}, roles=('admin',)) is True
    assert ev({'percentage': 0, 'roles': ['admin']}, roles=('student',)) is False


def test_a_roles_only_rollout_fails_closed_until_rbac_exists():
    # Phase 8 passes no roles, so a roles-only rollout excludes everyone.
    assert ev({'roles': ['admin']}) is False


def test_an_allowlist_only_rollout_is_on_for_the_listed_subject():
    assert ev({'users': [9]}, user_id=9) is True


def test_before_not_before_is_off():
    rollout = {'percentage': 100, 'not_before': '2026-07-01T00:00:00+00:00'}
    assert ev(rollout) is False


def test_after_not_after_is_off():
    rollout = {'percentage': 100, 'not_after': '2026-05-01T00:00:00+00:00'}
    assert ev(rollout) is False


def test_inside_the_window_is_evaluated_normally():
    rollout = {
        'percentage': 100,
        'not_before': '2026-05-01T00:00:00+00:00',
        'not_after': '2026-07-01T00:00:00+00:00',
    }
    assert ev(rollout) is True


def test_the_window_excludes_even_an_explicitly_allowed_user():
    # The window is checked first, so a named user is still out before it opens.
    rollout = {'users': [7], 'not_before': '2026-07-01T00:00:00Z'}
    assert ev(rollout, user_id=7) is False


def test_a_malformed_stored_rollout_degrades_instead_of_raising():
    # A hand-edited or programmatically-written bad row must not 500 every
    # request that reads the flag. Each of these previously raised. A value that
    # is not an object at all asserts nothing, so it reads as empty (on).
    assert ev(None) is True
    assert ev([1, 2], user_id=1) is True
    assert ev('percentage', user_id=1) is True
    assert ev(5, user_id=1) is True
    # A window field we cannot parse is not targeting: no rule -> everyone.
    assert ev({'not_before': 'not-a-date'}) is True
    assert ev({'not_after': '2026-01-01T00:00:00'}, user_id=1) is True  # naive


def test_a_rollout_with_unreadable_targeting_fails_closed():
    # A rollout that names a rule we could not read must not open the flag to
    # everyone: a corrupt "50% of users" silently becoming "100%" is the one
    # outcome a flag system must never produce.
    assert ev({'percentage': 'oops'}, user_id=1) is False
    assert ev({'percentage': 500}, user_id=1) is False
    assert ev({'users': 5}) is False  # not a list -> unreadable targeting
    assert ev({'spaces': 'x'}) is False  # not a list -> unreadable targeting
    # Fail-closed holds even beside a valid percentage: an unreadable allow-list
    # is not silently ignored, it turns the whole flag off.
    assert ev({'percentage': 100, 'users': 'oops'}, user_id=1) is False
    assert ev({'users': [7]}, user_id=8) is False  # named target, not this user
    assert ev({'roles': [{'unhashable': 1}]}) is False  # no matching role


def test_a_valid_empty_targeting_list_is_not_unreadable():
    # An empty list is a valid rollout (the write gate accepts it) that targets
    # nobody, so it reads as "no restriction", not as unreadable targeting. This
    # keeps the read path and the write gate in agreement.
    for rollout in ({'users': []}, {'spaces': []}, {'roles': []}, {'percentage': None}):
        validate_rollout(rollout)  # the write gate accepts it
        assert ev(rollout) is True  # so the read path must not fail it closed


# --- feature_enabled (the accessor) ----------------------------------------


def make_flag(key, *, enabled=True, rollout=None, **overrides):
    """Persist a flag without ``full_clean``, so a bad rollout can be stored too."""
    flag = FeatureFlag(key=key, enabled=enabled, rollout=rollout or {}, **overrides)
    flag.save()
    return flag


def test_an_unconfigured_flag_is_off_and_honours_the_default():
    assert feature_enabled('nope.never') is False
    assert feature_enabled('nope.never', default=True) is True


def test_a_disabled_flag_is_off_even_with_a_target_everyone_rollout():
    make_flag('off.flag', enabled=False, rollout={})
    assert feature_enabled('off.flag') is False


def test_the_master_switch_gates_the_rollout():
    make_flag('gated.flag', enabled=False, rollout={'percentage': 100})
    assert feature_enabled('gated.flag') is False


def test_an_enabled_flag_with_no_rollout_is_on_for_everyone():
    make_flag('on.flag', enabled=True, rollout={})
    assert feature_enabled('on.flag') is True


def test_the_accessor_forwards_the_user_to_the_evaluator():
    user = User.objects.create_user('alice', password='x')
    other = User.objects.create_user('bob', password='x')
    make_flag('size.flag', enabled=True, rollout={'percentage': 0, 'users': [user.pk]})

    assert feature_enabled('size.flag', user=user) is True
    assert feature_enabled('size.flag', user=other) is False


def test_the_accessor_forwards_a_space_to_the_evaluator():
    class Space:
        pk = 42

    make_flag('space.flag', enabled=True, rollout={'percentage': 0, 'spaces': [42]})
    assert feature_enabled('space.flag', space=Space()) is True


# --- Caching ----------------------------------------------------------------


def test_a_read_is_cached(django_assert_num_queries):
    make_flag('cached.flag', enabled=True, rollout={})
    feature_enabled('cached.flag')  # warm the cache
    with django_assert_num_queries(0):
        assert feature_enabled('cached.flag') is True


def test_the_cache_holds_the_row_not_the_resolved_boolean():
    # Caching the row is what keeps invalidation exact and lets a window be
    # re-decided on the next read instead of being frozen for a whole TTL.
    make_flag('row.flag', enabled=False, rollout={'percentage': 40})
    feature_enabled('row.flag')

    assert cache.get(flags.flag_cache_key('row.flag')) == {
        'enabled': False,
        'rollout': {'percentage': 40},
    }


def test_toggling_a_flag_is_visible_without_a_cache_flush():
    flag = make_flag('live.flag', enabled=True, rollout={})
    assert feature_enabled('live.flag') is True

    flag.enabled = False
    flag.save()

    assert feature_enabled('live.flag') is False


def test_creating_a_flag_clears_a_cached_miss():
    assert feature_enabled('later.flag') is False  # caches the miss

    make_flag('later.flag', enabled=True, rollout={})

    assert feature_enabled('later.flag') is True


def test_deleting_a_flag_makes_it_off_again():
    flag = make_flag('gone.flag', enabled=True, rollout={})
    assert feature_enabled('gone.flag') is True

    flag.delete()

    assert feature_enabled('gone.flag') is False


def test_renaming_a_flag_clears_the_old_keys_cache():
    flag = make_flag('old.name', enabled=True, rollout={})
    assert feature_enabled('old.name') is True  # caches the row under the old key

    flag.key = 'new.name'
    flag.save()

    # The old key has no row now, so it must read as unconfigured rather than as
    # the stale pre-rename row, which would serve a killed feature for a full TTL.
    assert feature_enabled('old.name') is False
    assert feature_enabled('new.name') is True


# --- FeatureFlag model ------------------------------------------------------


def test_clean_rejects_an_invalid_rollout():
    flag = FeatureFlag(key='bad.flag', enabled=True, rollout={'percentage': 150})
    with pytest.raises(ValidationError) as excinfo:
        flag.full_clean()
    assert 'rollout' in excinfo.value.message_dict


def test_clean_accepts_a_valid_rollout():
    FeatureFlag(key='ok.flag', enabled=True, rollout={'percentage': 50}).full_clean()


def test_clean_rejects_a_none_rollout():
    # The column is non-null, so ``clean`` must reject ``None`` rather than let
    # a programmatic writer hit an IntegrityError on save.
    flag = FeatureFlag(key='none.flag', enabled=True, rollout=None)
    with pytest.raises(ValidationError) as excinfo:
        flag.full_clean()
    assert 'rollout' in excinfo.value.message_dict


def test_str_shows_the_on_off_state():
    assert 'on' in str(FeatureFlag(key='a.flag', enabled=True))
    assert 'off' in str(FeatureFlag(key='a.flag', enabled=False))


def test_saving_a_flag_audits_it(events):
    make_flag('audited.flag', enabled=True, rollout={})
    writes = [event for event in events if event[0] == 'featureflag.write']
    assert writes and writes[0][1]['key'] == 'audited.flag'
    assert writes[0][1]['enabled'] is True


def test_deleting_a_flag_audits_it(events):
    flag = make_flag('del.flag')
    flag.delete()
    assert any(
        event[0] == 'featureflag.delete' and event[1]['key'] == 'del.flag'
        for event in events
    )


def test_the_six_v1_flags_are_seeded_and_off():
    seeded = {flag.key: flag for flag in FeatureFlag.objects.all()}
    assert set(seeded) >= {
        'rich_editor',
        'attachments',
        'bookmarks',
        'internal_links',
        'collections',
        'version_history',
    }
    assert all(not seeded[key].enabled for key in {
        'rich_editor', 'attachments', 'bookmarks', 'internal_links',
        'collections', 'version_history',
    })
    assert seeded['weekly_reports'].enabled is True
    assert seeded['roadmaps'].enabled is True
    assert seeded['study_schedules'].enabled is True
    assert all(flag.rollout == {} for flag in seeded.values())


# --- FeatureFlag admin ------------------------------------------------------


@pytest.fixture
def admin_client(client):
    user = User.objects.create_superuser('root', 'root@example.com', 'root-pass-123')
    client.force_login(user)
    return client


def add_url():
    return reverse('admin:core_featureflag_add')


def change_url(flag):
    return reverse('admin:core_featureflag_change', args=[flag.pk])


def test_feature_flag_is_registered_in_admin():
    assert FeatureFlag in admin.site._registry
    assert isinstance(admin.site._registry[FeatureFlag], FeatureFlagAdmin)


def test_add_and_change_pages_render(admin_client):
    flag = FeatureFlag.objects.get(key='bookmarks')
    assert admin_client.get(add_url()).status_code == 200
    assert admin_client.get(change_url(flag)).status_code == 200


def _payload(**overrides):
    payload = {
        'key': 'test.flag',
        'enabled': 'on',
        'rollout': '{"percentage": 50}',
        'description': 'from the admin',
    }
    payload.update(overrides)
    return payload


def test_admin_creates_a_valid_flag(admin_client):
    response = admin_client.post(add_url(), _payload())
    assert response.status_code == 302
    flag = FeatureFlag.objects.get(key='test.flag')
    assert flag.enabled is True
    assert flag.rollout == {'percentage': 50}


def test_admin_rejects_an_invalid_rollout(admin_client):
    response = admin_client.post(add_url(), _payload(rollout='{"percentage": 150}'))
    assert response.status_code == 200
    assert not FeatureFlag.objects.filter(key='test.flag').exists()


def test_admin_rejects_malformed_json(admin_client):
    response = admin_client.post(add_url(), _payload(rollout='{not json}'))
    assert response.status_code == 200
    assert not FeatureFlag.objects.filter(key='test.flag').exists()


def test_admin_treats_an_empty_rollout_as_target_everyone(admin_client):
    response = admin_client.post(add_url(), _payload(rollout=''))
    assert response.status_code == 302
    assert FeatureFlag.objects.get(key='test.flag').rollout == {}


def test_admin_changelist_survives_a_non_dict_stored_rollout(admin_client):
    # A row written outside the validator (hand edit, raw SQL) must not 500 the
    # changelist; the preview degrades to a label like SettingAdmin's does.
    FeatureFlag.objects.create(key='corrupt.flag', enabled=True, rollout=[1, 2])
    response = admin_client.get(reverse('admin:core_featureflag_changelist'))
    assert response.status_code == 200
    assert b'(invalid)' in response.content
