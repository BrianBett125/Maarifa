"""Phase 15 gate tests: the Markdown entry editor (preview pane + endpoint).

The plan's acceptance criteria drive this suite: saving preserves the Markdown,
the preview matches the server render, a fenced code block comes back
highlighted, and the ``rich_editor`` flag off falls back to the plain textarea
the app has always shown.

The property that matters most is parity: the preview and the stored
``body_html`` are the same bytes because both run ``core.config.render_markdown``.
``test_preview_matches_what_saving_stores`` pins exactly that -- it would fail if
the preview ever grew its own renderer and the two drifted.

The Pygments stylesheet is pinned too (the file equals what Pygments generates
for the renderer's ``css_class``), so a hand-edit or a version bump that moves
the styling surfaces as a diff rather than shipping silently.
"""

from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse

from core import rendering
from core.config import render_markdown
from core.models import FeatureFlag
from learning_logs.models import Entry, Topic
from learning_logs.views import RICH_EDITOR_FLAG

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'learning-logs-editor-tests',
    }
}

STYLESHEET = (
    Path(__file__).resolve().parent.parent
    / 'static'
    / 'learning_logs'
    / 'pygments.css'
)


@pytest.fixture(autouse=True)
def isolated_cache():
    """Run each test on a private in-process cache.

    ``feature_enabled`` caches the flag row, and the project cache is Redis and
    shared between runs; a test that read a row another test left behind would be
    flaky. The accessor's cache is swapped for a per-test LocMemCache and cleared.
    """
    with override_settings(CACHES=_CACHES):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture
def user(db):
    return User.objects.create_user(username='alice', password='alice-pass-123')


@pytest.fixture
def topic(user):
    return Topic.objects.create(text='Chess', owner=user)


@pytest.fixture
def entry(topic):
    return Entry.objects.create(topic=topic, body_markdown='Original.')


def enable_rich_editor():
    """Turn the ``rich_editor`` flag on for everyone (master switch, empty rollout)."""
    FeatureFlag.objects.update_or_create(
        key=RICH_EDITOR_FLAG, defaults={'enabled': True, 'rollout': {}}
    )


# --- Flag off: the plain textarea is the whole editor -----------------------


def test_new_entry_shows_the_plain_textarea_when_the_flag_is_off(client, user, topic):
    # The default state: the flag is seeded off, so no preview appears.
    client.force_login(user)
    html = client.get(reverse('learning_logs:new_entry', args=[topic.id])).content.decode()
    assert 'id="id_body_markdown"' in html
    assert 'id="entry-preview"' not in html
    assert reverse('learning_logs:preview_markdown') not in html


def test_edit_entry_shows_the_plain_textarea_when_the_flag_is_off(client, user, entry):
    client.force_login(user)
    html = client.get(reverse('learning_logs:edit_entry', args=[entry.id])).content.decode()
    assert 'id="id_body_markdown"' in html
    assert 'id="entry-preview"' not in html


# --- Flag on: the preview pane and its endpoint ------------------------------


def test_new_entry_shows_the_preview_pane_when_the_flag_is_on(client, user, topic):
    enable_rich_editor()
    client.force_login(user)
    html = client.get(reverse('learning_logs:new_entry', args=[topic.id])).content.decode()
    assert 'id="id_body_markdown"' in html  # the textarea is still there
    assert 'id="entry-preview"' in html
    assert reverse('learning_logs:preview_markdown') in html


def test_edit_entry_shows_the_preview_pane_when_the_flag_is_on(client, user, entry):
    enable_rich_editor()
    client.force_login(user)
    html = client.get(reverse('learning_logs:edit_entry', args=[entry.id])).content.decode()
    assert 'id="entry-preview"' in html
    assert reverse('learning_logs:preview_markdown') in html


def test_the_editor_does_not_add_a_visible_label_to_the_field(client, user, topic):
    # Phase 8's accessibility fix keeps the field named by aria-label only; the
    # editor must not reintroduce the visible <label for="id_body_markdown">.
    enable_rich_editor()
    client.force_login(user)
    html = client.get(reverse('learning_logs:new_entry', args=[topic.id])).content.decode()
    assert 'aria-label="Entry text"' in html
    assert 'for="id_body_markdown"' not in html


def test_the_preview_pane_is_a_labelled_region_not_a_live_region(client, user, topic):
    # The pane's whole innerHTML is replaced on every debounced render. A live
    # region there would re-announce the entire preview on each keystroke pause,
    # so it is a labelled region and status goes through a dedicated node.
    enable_rich_editor()
    client.force_login(user)
    html = client.get(reverse('learning_logs:new_entry', args=[topic.id])).content.decode()
    assert 'aria-labelledby="entry-preview-heading"' in html
    assert '<h2 class="mf-editor-preview__title" id="entry-preview-heading">Live preview</h2>' in html
    assert 'id="entry-preview-status"' in html
    assert 'role="status"' in html
    assert 'aria-live' not in html


def test_the_preview_pane_ships_an_empty_state(client, user, topic):
    # Server-rendered, so the pane explains itself before any script runs.
    enable_rich_editor()
    client.force_login(user)
    html = client.get(reverse('learning_logs:new_entry', args=[topic.id])).content.decode()
    assert 'Markdown preview appears here as you type.' in html


# --- Saving still preserves the Markdown ------------------------------------


def test_saving_still_stores_the_markdown_with_the_editor_on(client, user, topic):
    enable_rich_editor()
    client.force_login(user)
    markdown = '# Title\n\nSome **bold** text.'
    response = client.post(
        reverse('learning_logs:new_entry', args=[topic.id]),
        {'body_markdown': markdown},
    )
    assert response.status_code == 302
    assert Entry.objects.get(topic=topic).body_markdown == markdown


def test_saving_a_body_over_the_render_bound_is_a_form_error(client, user, topic):
    # Entry.save renders the body, so an over-bound body would raise there and
    # 500. EntryForm.clean_body_markdown surfaces the same bound as an inline
    # error instead: the form re-renders (200) and nothing is written.
    enable_rich_editor()
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:new_entry', args=[topic.id]),
        {'body_markdown': '*' * (rendering.MAX_EMPHASIS_MARKERS + 1)},
    )
    assert response.status_code == 200
    assert not Entry.objects.filter(topic=topic).exists()
    assert 'emphasis markers' in response.content.decode()


# --- The preview endpoint ----------------------------------------------------


def test_preview_requires_login(client):
    response = client.post(reverse('learning_logs:preview_markdown'), {'body_markdown': 'x'})
    assert response.status_code == 302
    assert reverse('accounts:login') in response['Location']


def test_preview_rejects_get(client, user):
    enable_rich_editor()
    client.force_login(user)
    response = client.get(reverse('learning_logs:preview_markdown'))
    assert response.status_code == 405


def test_preview_is_unavailable_when_the_flag_is_off(client, user):
    # The flag controls the capability, not merely whether the button is drawn.
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:preview_markdown'), {'body_markdown': 'x'}
    )
    assert response.status_code == 404


def test_preview_rejects_a_post_without_a_csrf_token(user):
    # The endpoint is state-free, but it is still a POST and must pass Django's
    # CSRF check: a token is required, and the pane's script sends the token from
    # the form it lives in (see _markdown_editor.html).
    enable_rich_editor()
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(user)
    response = csrf_client.post(
        reverse('learning_logs:preview_markdown'), {'body_markdown': 'x'}
    )
    assert response.status_code == 403


def test_preview_returns_the_rendered_html(client, user):
    enable_rich_editor()
    client.force_login(user)
    markdown = 'Some *em* and a [link](https://example.com).'
    response = client.post(
        reverse('learning_logs:preview_markdown'), {'body_markdown': markdown}
    )
    assert response.status_code == 200
    assert response.json()['html'] == render_markdown(markdown)


def test_preview_of_an_empty_body_is_empty(client, user):
    enable_rich_editor()
    client.force_login(user)
    response = client.post(reverse('learning_logs:preview_markdown'), {'body_markdown': ''})
    assert response.json()['html'] == ''


def test_preview_rejects_a_body_over_the_render_bound(client, user):
    # The Phase 13 render bound (core.rendering) is what keeps this state-free
    # endpoint from being a cheap way to pin a worker: an over-bound body is a
    # 413 with an error message, never a 500 and never the quadratic parse.
    enable_rich_editor()
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:preview_markdown'),
        {'body_markdown': '*' * (rendering.MAX_EMPHASIS_MARKERS + 1)},
    )
    assert response.status_code == 413
    assert 'error' in response.json()
    assert 'html' not in response.json()


def test_preview_sanitizes_a_script_payload(client, user):
    enable_rich_editor()
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:preview_markdown'),
        {'body_markdown': '<script>alert(1)</script>knock knock'},
    )
    html = response.json()['html']
    assert '<script' not in html.lower()
    assert 'alert(1)' not in html
    assert 'knock knock' in html


def test_preview_highlights_a_fenced_code_block(client, user):
    enable_rich_editor()
    client.force_login(user)
    response = client.post(
        reverse('learning_logs:preview_markdown'),
        {'body_markdown': '```python\nprint("hi")\n```'},
    )
    html = response.json()['html']
    assert 'class="highlight"' in html
    assert '<span' in html


def test_preview_matches_what_saving_stores(client, user, topic):
    # The whole point of routing both through core.config.render_markdown: the
    # pane the author reads while writing is byte-for-byte the stored render.
    enable_rich_editor()
    client.force_login(user)
    markdown = '# Heading\n\n```python\nprint("hi")\n```\n\nA [link](https://example.com).'
    preview = client.post(
        reverse('learning_logs:preview_markdown'), {'body_markdown': markdown}
    ).json()['html']
    client.post(reverse('learning_logs:new_entry', args=[topic.id]), {'body_markdown': markdown})
    assert Entry.objects.get(topic=topic).body_html == preview


# --- The syntax-highlighting stylesheet -------------------------------------


def test_the_shipped_stylesheet_is_what_pygments_generates():
    from pygments.formatters import HtmlFormatter

    expected = HtmlFormatter(
        style='default', cssclass='highlight'
    ).get_style_defs('.highlight') + '\n'
    assert STYLESHEET.read_text(encoding='utf-8') == expected


def test_the_stylesheet_targets_the_renderers_highlight_class():
    css = STYLESHEET.read_text(encoding='utf-8')
    assert '.highlight {' in css
    # A token rule, so code is actually colored and not just backgrounded.
    assert '.highlight .k {' in css


def test_the_base_template_links_the_stylesheet(client):
    html = client.get(reverse('learning_logs:index')).content.decode()
    assert 'learning_logs/pygments.css' in html
