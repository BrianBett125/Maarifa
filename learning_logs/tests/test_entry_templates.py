"""G1.6 gate coverage for reusable entry templates."""

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse

from core.config import render_markdown
from core.models import FeatureFlag, Role, RoleAssignment, Setting
from learning_logs.models import Entry, EntryTemplate, Topic

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'entry-template-tests',
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    with override_settings(CACHES=_CACHES):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture
def user(db):
    return User.objects.create_user(username='template-owner', password='template-pass-123')


@pytest.fixture
def topic(user):
    return Topic.objects.create(owner=user, text='Biology')


@pytest.fixture
def entry(topic):
    return Entry.objects.create(topic=topic, title='Cell walls', body_markdown='# Cell walls\n\nPlant cells have walls.')


def enable_templates():
    FeatureFlag.objects.update_or_create(
        key='entry_templates', defaults={'enabled': True, 'rollout': {}},
    )


def test_seven_system_templates_are_seeded_and_renderable():
    templates = list(EntryTemplate.objects.filter(
        is_system=True, owner__isnull=True, locale='en'
    ))
    assert len(templates) == 7
    assert {row.name for row in templates} == {
        'Cornell notes', 'Feynman technique', 'Daily learning log',
        'Code snippet and explanation', 'Book notes', 'Problem and solution',
        'First learning note',
    }
    for row in templates:
        row.full_clean()
        html = render_markdown(row.body_markdown)
        assert html.strip()
        assert '<script' not in html.lower()


def test_new_entry_prefills_a_visible_system_template(client, user, topic):
    enable_templates()
    client.force_login(user)
    row = EntryTemplate.objects.get(name='Daily learning log', locale='en')
    response = client.get(reverse('learning_logs:new_entry', args=[topic.pk]), {'template': row.pk})
    assert response.status_code == 200
    assert '# Today I learned' in response.content.decode()


def test_new_entry_cannot_select_another_users_template(client, user, topic):
    enable_templates()
    other = User.objects.create_user(username='other-template-owner', password='other-pass-123')
    row = EntryTemplate.objects.create(owner=other, name='Private', body_markdown='Private structure')
    client.force_login(user)
    response = client.get(reverse('learning_logs:new_entry', args=[topic.pk]), {'template': row.pk})
    assert response.status_code == 404


def test_template_flag_hides_picker_and_management_routes(client, user, topic):
    client.force_login(user)
    picker = client.get(reverse('learning_logs:template_picker'), {'topic': topic.pk})
    assert picker.status_code == 404
    page = client.get(reverse('learning_logs:new_entry', args=[topic.pk]))
    assert b'Choose a writing template' not in page.content


def test_picker_returns_a_fragment_for_htmx_with_vary_header(client, user, topic):
    enable_templates()
    client.force_login(user)
    response = client.get(
        reverse('learning_logs:template_picker'), {'topic': topic.pk},
        HTTP_HX_REQUEST='true',
    )
    assert response.status_code == 200
    assert b'<!doctype html>' not in response.content.lower()
    assert 'HX-Request' in response.headers['Vary']
    assert b'Cornell notes' in response.content


def test_picker_supports_a_full_page_and_rejects_missing_or_malformed_topic(client, user, topic):
    enable_templates()
    client.force_login(user)
    full_page = client.get(reverse('learning_logs:template_picker'), {'topic': topic.pk})
    assert full_page.status_code == 200
    assert b'<!doctype html>' in full_page.content.lower()
    assert client.get(reverse('learning_logs:template_picker')).status_code == 404
    assert client.get(reverse('learning_logs:template_picker'), {'topic': 'invalid'}).status_code == 404


def test_malformed_template_query_returns_404(client, user, topic):
    enable_templates()
    client.force_login(user)
    response = client.get(reverse('learning_logs:new_entry', args=[topic.pk]), {'template': 'invalid'})
    assert response.status_code == 404


def test_picker_escapes_untrusted_markdown_but_renders_sanitized_output(client, user, topic):
    enable_templates()
    row = EntryTemplate.objects.create(owner=user, name='Safe', body_markdown='<script>alert(1)</script>\n\n**note**')
    client.force_login(user)
    response = client.get(reverse('learning_logs:template_picker'), {'topic': topic.pk})
    html = response.content.decode()
    assert '<script>alert(1)</script>' not in html
    assert '<strong>note</strong>' in html
    assert str(row.pk) in html


def test_save_as_template_uses_the_owned_entry_body_and_assigns_owner(client, user, entry):
    enable_templates()
    client.force_login(user)
    response = client.post(reverse('learning_logs:save_as_template', args=[entry.pk]), {
        'name': 'My cell notes', 'description': 'Review later',
        'body_markdown': '# attacker supplied content',
    })
    assert response.status_code == 302
    saved = EntryTemplate.objects.get(owner=user, name='My cell notes')
    assert saved.body_markdown == entry.body_markdown
    assert saved.is_system is False


def test_save_as_template_is_owner_scoped(client, user):
    enable_templates()
    other = User.objects.create_user(username='entry-owner', password='other-pass-123')
    topic = Topic.objects.create(owner=other, text='Private topic')
    entry = Entry.objects.create(topic=topic, body_markdown='private')
    client.force_login(user)
    response = client.post(reverse('learning_logs:save_as_template', args=[entry.pk]), {'name': 'x'})
    assert response.status_code == 404


def test_save_as_template_rejects_invalid_name(client, user, entry):
    enable_templates()
    client.force_login(user)
    response = client.post(reverse('learning_logs:save_as_template', args=[entry.pk]), {
        'name': '   ', 'description': '', 'body_markdown': entry.body_markdown,
    })
    assert response.status_code == 422
    assert not EntryTemplate.objects.filter(owner=user).exists()


def test_template_cap_is_enforced_on_the_server(client, user, entry):
    enable_templates()
    Setting.objects.update_or_create(
        key='templates.max_per_user', scope_type='global', scope_id=None,
        defaults={'value': 0, 'value_type': 'int', 'description': 'test cap'},
    )
    client.force_login(user)
    response = client.post(reverse('learning_logs:save_as_template', args=[entry.pk]), {
        'name': 'Over limit', 'description': '', 'body_markdown': entry.body_markdown,
    })
    assert response.status_code == 422
    assert not EntryTemplate.objects.filter(owner=user).exists()
    assert b'reached the limit' in response.content


def test_learners_cannot_edit_system_or_other_users_templates(client, user):
    enable_templates()
    system = EntryTemplate.objects.get(name='Cornell notes')
    other = User.objects.create_user(username='another-template-owner', password='other-pass-123')
    private = EntryTemplate.objects.create(owner=other, name='Private template', body_markdown='body')
    client.force_login(user)
    for row in (system, private):
        assert client.get(reverse('learning_logs:template_edit', args=[row.pk])).status_code == 404
        assert client.post(reverse('learning_logs:template_delete', args=[row.pk])).status_code == 404
    assert EntryTemplate.objects.filter(pk=system.pk).exists()
    assert EntryTemplate.objects.filter(pk=private.pk).exists()


def test_template_management_requires_entry_create_permission(client, user):
    enable_templates()
    viewer = Role.objects.get(name='viewer')
    RoleAssignment.objects.filter(user=user, role__name='owner').delete()
    RoleAssignment.objects.create(role=viewer, user=user, scope_type='global', scope_id=None)
    row = EntryTemplate.objects.create(owner=user, name='Read only', body_markdown='body')
    client.force_login(user)
    assert client.get(reverse('learning_logs:template_edit', args=[row.pk])).status_code == 403
    assert client.post(reverse('learning_logs:template_delete', args=[row.pk])).status_code == 403


def test_learner_can_edit_and_delete_only_their_own_template(client, user):
    enable_templates()
    row = EntryTemplate.objects.create(owner=user, name='My template', body_markdown='## Start')
    client.force_login(user)
    assert client.get(reverse('learning_logs:template_edit', args=[row.pk])).status_code == 200
    edited = client.post(reverse('learning_logs:template_edit', args=[row.pk]), {
        'name': 'Updated', 'description': 'Changed', 'body_markdown': '# New start',
    })
    assert edited.status_code == 302
    row.refresh_from_db()
    assert row.name == 'Updated'
    deleted = client.post(reverse('learning_logs:template_delete', args=[row.pk]))
    assert deleted.status_code == 302
    assert not EntryTemplate.objects.filter(pk=row.pk).exists()


def test_entry_template_model_rejects_invalid_owner_and_oversized_markdown(user):
    with pytest.raises(ValidationError):
        EntryTemplate(owner=user, name='System spoof', body_markdown='body', is_system=True).full_clean()
    with pytest.raises(ValidationError):
        EntryTemplate(owner=user, name='Too long', body_markdown='x' * 200_001).full_clean()


def test_editor_controls_are_progressive_and_has_split_and_focus_regions(client, user, topic):
    client.force_login(user)
    html = client.get(reverse('learning_logs:new_entry', args=[topic.pk])).content.decode()
    assert 'id="id_body_markdown"' in html
    assert 'data-editor-controls hidden' in html
    assert 'data-editor-split-root' in html
    assert 'data-focus-editor' in html
    assert 'data-editor-help-dialog' in html


def test_focus_editor_is_registered_once_as_a_module():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    main = (root / 'theme/static/theme/js/main.js').read_text()
    assert "import { init as initFocusEditor } from './focus-editor.js';" in main
    assert "document.querySelectorAll('[data-focus-editor]').forEach((el) => initFocusEditor(el));" in main
