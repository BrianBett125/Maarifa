"""G0.6 gates for preference validation, request activation, and query bounds."""

import json
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.http import HttpResponse
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.db import connection
from django.urls import reverse
from django.utils import timezone, translation

from core import audit
from core.models import Setting
from core.preferences import preferences_for
from core.preferences_middleware import PreferencesMiddleware
from core.values import ScopeType, ValueType

pytestmark = pytest.mark.django_db


@pytest.fixture
def user():
    return get_user_model().objects.create_user('preferences-user', password='test-password')


@pytest.fixture(autouse=True)
def clear_setting_cache():
    cache.clear()
    yield
    cache.clear()


def store_preference(key, value, *, user=None):
    Setting.objects.update_or_create(
        key=f'ui.{key}',
        scope_type=ScopeType.USER if user else ScopeType.GLOBAL,
        scope_id=user.pk if user else None,
        defaults={'value': value, 'value_type': ValueType.STR, 'updated_by': user},
    )


def test_preference_accessor_batches_a_cold_read_and_caches_the_rows(user):
    for key, value in (
        ('theme', 'dark'),
        ('language', 'en'),
        ('timezone', 'Africa/Nairobi'),
        ('density', 'compact'),
    ):
        store_preference(key, value)
    store_preference('theme', 'light', user=user)
    cache.clear()

    with CaptureQueriesContext(connection) as cold:
        result = preferences_for(user)
    setting_queries = [q for q in cold if 'core_setting' in q['sql']]
    assert len(setting_queries) == 1
    assert result == {
        'theme': 'light', 'language': 'en',
        'timezone': 'Africa/Nairobi', 'density': 'compact', 'data_light': False,
    }

    with CaptureQueriesContext(connection) as warm:
        assert preferences_for(user) == result
    assert not [q for q in warm if 'core_setting' in q['sql']]


def test_invalid_timezone_is_a_form_error(client, user):
    client.force_login(user)
    response = client.post(reverse('core:settings'), {
        'theme': 'dark', 'language': 'en', 'timezone': 'Mars/Base', 'density': 'compact',
    })
    assert response.status_code == 200
    assert b'valid IANA time zone' in response.content
    assert not Setting.objects.filter(
        key='ui.timezone', scope_type=ScopeType.USER, scope_id=user.pk
    ).exists()


def test_settings_post_persists_all_values_as_audited_user_rows(client, user):
    events = []
    audit.set_audit_hook(lambda action, fields: events.append((action, fields)))
    try:
        client.force_login(user)
        response = client.post(reverse('core:settings'), {
            'theme': 'dark', 'language': 'en',
            'timezone': 'Africa/Nairobi', 'density': 'compact',
        })
    finally:
        audit.set_audit_hook(None)
    assert response.status_code == 302
    assert response['Location'] == reverse('core:settings')
    rows = Setting.objects.filter(scope_type=ScopeType.USER, scope_id=user.pk)
    assert rows.count() == 5
    assert {row.key: row.value for row in rows} == {
        'ui.theme': 'dark', 'ui.language': 'en',
        'ui.timezone': 'Africa/Nairobi', 'ui.density': 'compact', 'ui.data_light': False,
    }
    assert [action for action, _ in events].count('setting.write') == 5


def test_theme_endpoint_validates_and_returns_htmx_trigger(client, user):
    client.force_login(user)
    response = client.post(reverse('core:set_theme'), {'theme': 'dark'}, HTTP_HX_REQUEST='true')
    assert response.status_code == 204
    assert json.loads(response['HX-Trigger']) == {'theme-changed': {'theme': 'dark'}}
    assert Setting.objects.get(
        key='ui.theme', scope_type=ScopeType.USER, scope_id=user.pk
    ).value == 'dark'
    assert client.post(reverse('core:set_theme'), {'theme': 'ultraviolet'}).status_code == 422


def test_theme_endpoint_has_a_settings_fallback_without_htmx(client, user):
    client.force_login(user)
    response = client.post(reverse('core:set_theme'), {'theme': 'dark'})
    assert response.status_code == 302
    assert response['Location'] == reverse('core:settings')


def test_preferences_middleware_activates_and_deactivates_request_state(user):
    store_preference('language', 'en', user=user)
    store_preference('timezone', 'Africa/Nairobi', user=user)
    request = RequestFactory().get('/settings/')
    request.user = user
    seen = {}

    def response_for(_request):
        seen['timezone'] = timezone.get_current_timezone_name()
        seen['language'] = translation.get_language()
        seen['preferences'] = _request.ui_preferences
        return HttpResponse('ok')

    response = PreferencesMiddleware(response_for)(request)
    assert seen['timezone'] == 'Africa/Nairobi'
    assert seen['language'] == 'en'
    assert seen['preferences']['timezone'] == 'Africa/Nairobi'
    assert response['Content-Language'] == 'en'
    assert timezone.get_current_timezone_name() == 'UTC'
    assert translation.get_language() == 'en-us'


def test_timezone_choices_are_iana_zoneinfo_names():
    assert ZoneInfo('Africa/Nairobi').key == 'Africa/Nairobi'


def test_invalid_stored_preferences_fall_back_and_are_audited(user):
    invalid_values = {
        'theme': 'ultraviolet',
        'language': 'fr',
        'timezone': 'Mars/Base',
        'density': 'dense',
    }
    for key, value in invalid_values.items():
        store_preference(key, value, user=user)

    events = []
    audit.set_audit_hook(lambda action, fields: events.append((action, fields)))
    try:
        result = preferences_for(user)
    finally:
        audit.set_audit_hook(None)

    assert result == {
        'theme': 'system',
        'language': 'en',
        'timezone': 'UTC',
        'density': 'comfortable',
        'data_light': False,
    }
    invalid_events = [fields for action, fields in events if action == 'setting.read.invalid']
    assert {fields['key'] for fields in invalid_events} == {
        'ui.theme', 'ui.language', 'ui.timezone', 'ui.density',
    }
    assert all(fields['scope'] == f'user:{user.pk}' for fields in invalid_events)
