"""Phase 11 gate tests: notification templates, from the pure renderer to the admin.

Message wording is data (plan §1.4): a task resolves a ``NotificationTemplate``
row and renders it against a context, so an operator edits the wording in the
admin and the next message changes with no deploy. The properties that matter are
pinned here: the write gate rejects a template whose placeholders and declared
variables disagree, the renderer fails loudly on a missing value, the read path
caches the row so an edit is visible with no flush, and an inactive template is
unresolvable. The layout mirrors the engine it tests -- pure logic first, then
the accessor, then the model and admin.
"""

import pytest
from django.contrib import admin
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse

from core import audit, notifications
from core.admin import NotificationTemplateAdmin
from core.config import (
    NotificationNotConfigured,
    notification_template,
    render_notification,
)
from core.models import NotificationTemplate
from core.notifications import (
    NotificationChannel,
    TemplateRenderError,
    extract_variables,
    render,
    render_text,
    template_cache_key,
    validate_template,
)

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'core-notifications-tests',
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    """Run each test on a private in-process cache.

    The project cache is Redis and is shared between runs; a read-path test that
    saw a row another test left behind would be flaky. The accessor's cache is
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


# --- validate_template (write time) ----------------------------------------


@pytest.mark.parametrize(
    ('subject', 'body', 'variables'),
    [
        ('', 'A static message.', []),
        ('Hi {{ name }}', 'Body for {{ name }}.', ['name']),
        ('Subject', 'Body with {{ a }} and {{ b }}.', ['a', 'b']),
        ('{{ a }}', '{{ a }} again.', ['a']),
    ],
)
def test_valid_templates_pass(subject, body, variables):
    validate_template(subject, body, variables)


@pytest.mark.parametrize(
    ('subject', 'body', 'variables'),
    [
        ('Subject', '', []),  # empty body
        ('Subject', '   ', []),  # whitespace-only body
        ('Subject', None, []),  # not a string
        (None, 'Body.', []),  # subject not a string
        ('Subject', 'Body {{ name }}.', []),  # undeclared placeholder
        ('', 'Body.', ['name']),  # declared but unused
        ('Hi {{ name }}', 'Body {{ other }}.', ['name']),  # one of two undeclared
        ('Hi {{ name }}', 'Body.', ['name', 'name']),  # duplicate declaration
        ('', 'Body.', 'name'),  # variables not a list
        ('', 'Body.', ['not a name']),  # not an identifier
        ('', 'Body.', ['1bad']),  # leading digit
        ('', 'Body.', [1]),  # not a string
    ],
)
def test_invalid_templates_are_rejected(subject, body, variables):
    with pytest.raises(ValueError):
        validate_template(subject, body, variables)


def test_a_closed_grammar_leaves_unknown_syntax_verbatim():
    # ``{% if %}`` and ``{{ a + b }}`` are not placeholders, so they are not
    # extracted -- a body using them is a static string, not a template rule.
    assert extract_variables('{% if x %}', '{{ a + b }}', '{{}}') == set()
    # ...which means such a body with no declared variables is a valid template.
    validate_template('', 'Value: {{ a + b }}', [])


# --- extract_variables / render_text / render (pure) -----------------------


def test_extract_variables_reads_across_texts():
    assert extract_variables('Hi {{ name }}', 'You have {{ count }} items.') == {
        'name',
        'count',
    }


def test_extract_variables_tolerates_inner_whitespace():
    assert extract_variables('{{name}}', '{{  name  }}') == {'name'}


def test_render_text_substitutes_each_placeholder():
    assert render_text('Hi {{ name }}, {{ n }} items.', {'name': 'Ann', 'n': 3}) == (
        'Hi Ann, 3 items.'
    )


def test_render_text_substitutes_a_repeated_placeholder():
    assert render_text('{{ a }} {{ a }}', {'a': 'x'}) == 'x x'


def test_render_text_raises_on_a_missing_value():
    with pytest.raises(TemplateRenderError):
        render_text('Hi {{ name }}.', {})


def test_render_text_raises_when_context_is_none():
    with pytest.raises(TemplateRenderError):
        render_text('Hi {{ name }}.', None)


def test_render_returns_a_rendered_notification():
    result = render('email', 'Hi {{ name }}', 'Body {{ name }}', {'name': 'Ann'})
    assert result == notifications.RenderedNotification(
        channel='email', subject='Hi Ann', body='Body Ann'
    )


def test_notification_channel_values_are_fixed():
    assert NotificationChannel.EMAIL.value == 'email'
    assert NotificationChannel.PUSH.value == 'push'
    assert NotificationChannel.IN_APP.value == 'in_app'


# --- render_notification (the read path) -----------------------------------


def make_template(key, **overrides):
    """Persist a template without ``full_clean``, so a bad row can be stored too."""
    defaults = {
        'channel': 'email',
        'subject': 'Hi {{ name }}',
        'body': 'Body for {{ name }}.',
        'variables': ['name'],
        'is_active': True,
    }
    defaults.update(overrides)
    template = NotificationTemplate(key=key, **defaults)
    template.save()
    return template


def test_an_unconfigured_template_raises():
    assert notification_template('nope.never') is None
    with pytest.raises(NotificationNotConfigured):
        render_notification('nope.never', {'name': 'Ann'})


def test_an_inactive_template_is_unresolvable():
    make_template('off.template', is_active=False)
    assert notification_template('off.template') is None
    with pytest.raises(NotificationNotConfigured):
        render_notification('off.template', {'name': 'Ann'})


def test_the_read_path_renders_the_active_row():
    make_template('greet.hello')
    result = render_notification('greet.hello', {'name': 'Ann'})
    assert (result.channel, result.subject, result.body) == (
        'email',
        'Hi Ann',
        'Body for Ann.',
    )


def test_the_read_path_does_not_mutate_the_caller_context():
    make_template('greet.safe')
    context = {'name': 'Ann'}
    render_notification('greet.safe', context)
    assert context == {'name': 'Ann'}


def test_a_missing_value_reaches_the_caller():
    make_template('greet.missing')
    with pytest.raises(TemplateRenderError):
        render_notification('greet.missing', {})


# --- Caching ----------------------------------------------------------------


def test_a_read_is_cached(django_assert_num_queries):
    make_template('cached.template')
    render_notification('cached.template', {'name': 'Ann'})  # warm the cache
    with django_assert_num_queries(0):
        assert notification_template('cached.template')['channel'] == 'email'


def test_the_cache_holds_the_row_not_the_rendered_message():
    make_template('row.template', subject='Hi {{ name }}')
    notification_template('row.template')

    assert cache.get(template_cache_key('row.template')) == {
        'channel': 'email',
        'subject': 'Hi {{ name }}',
        'body': 'Body for {{ name }}.',
        'variables': ['name'],
        'is_active': True,
    }


def test_editing_a_template_is_visible_without_a_cache_flush():
    template = make_template('live.template')
    assert render_notification('live.template', {'name': 'Ann'}).subject == 'Hi Ann'

    template.subject = 'Hello {{ name }}'
    template.save()

    assert render_notification('live.template', {'name': 'Ann'}).subject == (
        'Hello Ann'
    )


def test_deactivating_a_template_takes_effect_without_a_flush():
    template = make_template('toggle.template')
    assert notification_template('toggle.template') is not None

    template.is_active = False
    template.save()

    assert notification_template('toggle.template') is None


def test_creating_a_template_clears_a_cached_miss():
    assert notification_template('later.template') is None  # caches the miss

    make_template('later.template')

    assert notification_template('later.template') is not None


def test_deleting_a_template_makes_it_unresolvable_again():
    template = make_template('gone.template')
    assert notification_template('gone.template') is not None

    template.delete()

    assert notification_template('gone.template') is None


def test_renaming_a_template_clears_the_old_keys_cache():
    template = make_template('old.name')
    assert notification_template('old.name') is not None  # caches under old key

    template.key = 'new.name'
    template.save()

    # The old key has no row now, so it must read as unconfigured rather than as
    # the stale pre-rename row, which would serve the wrong wording for a TTL.
    assert notification_template('old.name') is None
    assert notification_template('new.name') is not None


# --- NotificationTemplate model --------------------------------------------


def test_clean_rejects_an_undeclared_placeholder():
    template = NotificationTemplate(
        key='bad.template',
        channel='email',
        subject='Hi {{ name }}',
        body='Hi {{ typo }}',
        variables=['name'],
    )
    with pytest.raises(ValidationError) as excinfo:
        template.full_clean()
    assert 'body' in excinfo.value.message_dict


def test_clean_accepts_a_coherent_template():
    NotificationTemplate(
        key='ok.template',
        channel='email',
        subject='Hi {{ name }}',
        body='Body {{ name }}.',
        variables=['name'],
    ).full_clean()


def test_str_shows_the_channel_and_state():
    template = NotificationTemplate(key='a.template', channel='email', is_active=True)
    assert 'email' in str(template) and 'active' in str(template)
    template.is_active = False
    assert 'inactive' in str(template)


def test_saving_a_template_audits_it(events):
    make_template('audited.template')
    writes = [event for event in events if event[0] == 'notificationtemplate.write']
    assert writes and writes[0][1]['key'] == 'audited.template'
    assert writes[0][1]['channel'] == 'email'
    assert writes[0][1]['is_active'] is True


def test_deleting_a_template_audits_it(events):
    template = make_template('del.template')
    template.delete()
    assert any(
        event[0] == 'notificationtemplate.delete' and event[1]['key'] == 'del.template'
        for event in events
    )


def test_initial_notification_templates_have_expected_activation_state():
    seeded = {
        row.key: row
        for row in NotificationTemplate.objects.filter(locale='en')
    }
    assert set(seeded) >= {'reminder.due', 'reminder.due_review', 'reminder.revision', 'report.weekly'}
    assert seeded['email.verify'].is_active is True
    assert seeded['reminder.due'].is_active is True
    assert seeded['report.weekly'].is_active is True
    assert seeded['reminder.due_review'].is_active is True
    for key, row in seeded.items():
        if key not in {'email.verify', 'reminder.due', 'reminder.due_review', 'report.weekly'}:
            assert row.is_active is False
        # The seeded body and its declared variables agree, so the row the admin
        # will activate is already past the write gate.
        validate_template(row.subject, row.body, row.variables)


# --- NotificationTemplate admin ---------------------------------------------


@pytest.fixture
def admin_client(client):
    user = User.objects.create_superuser('root', 'root@example.com', 'root-pass-123')
    client.force_login(user)
    return client


def add_url():
    return reverse('admin:core_notificationtemplate_add')


def change_url(template):
    return reverse('admin:core_notificationtemplate_change', args=[template.pk])


def test_notification_template_is_registered_in_admin():
    assert NotificationTemplate in admin.site._registry
    assert isinstance(
        admin.site._registry[NotificationTemplate], NotificationTemplateAdmin
    )


def test_add_and_change_pages_render(admin_client):
    template = NotificationTemplate.objects.get(key='reminder.due', locale='en')
    assert admin_client.get(add_url()).status_code == 200
    assert admin_client.get(change_url(template)).status_code == 200


def _payload(**overrides):
    payload = {
        'key': 'test.template',
        'locale': 'en',
        'channel': 'email',
        'subject': 'Hi {{ name }}',
        'body': 'Body for {{ name }}.',
        'variables': '["name"]',
        'is_active': 'on',
        'description': 'from the admin',
    }
    payload.update(overrides)
    return payload


def test_admin_creates_a_valid_template(admin_client):
    response = admin_client.post(add_url(), _payload())
    assert response.status_code == 302
    template = NotificationTemplate.objects.get(key='test.template')
    assert template.variables == ['name']
    assert template.is_active is True


def test_admin_rejects_an_undeclared_placeholder(admin_client):
    response = admin_client.post(add_url(), _payload(body='Hi {{ typo }}'))
    assert response.status_code == 200
    assert not NotificationTemplate.objects.filter(key='test.template').exists()


def test_admin_treats_empty_variables_as_no_placeholders(admin_client):
    response = admin_client.post(add_url(), _payload(subject='Static', body='Body.', variables=''))
    assert response.status_code == 302
    assert NotificationTemplate.objects.get(key='test.template').variables == []


def test_admin_changelist_survives_a_non_list_stored_variables(admin_client):
    # A row written outside the validator (hand edit, raw SQL) must not 500 the
    # changelist; the preview degrades to a label like the other admins do.
    NotificationTemplate.objects.create(
        key='corrupt.template',
        channel='email',
        body='Body.',
        variables={'not': 'a list'},
        is_active=True,
    )
    response = admin_client.get(reverse('admin:core_notificationtemplate_changelist'))
    assert response.status_code == 200
    assert b'(invalid)' in response.content
