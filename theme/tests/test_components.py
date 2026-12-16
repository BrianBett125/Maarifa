"""Gate tests for the ``theme`` components (frontend.md Phases F2-F3).

Phase F2 ships one component include -- ``icon.html`` -- and these tests pin what
a caller depends on: the reference resolves into the self-hosted sprite, the icon
is hidden from assistive tech unless it is given a label, and an extra class is
appended without dropping the base class.

Phase F3 ships the CSS component layer (``.mf-btn`` ... ``.mf-empty``) and its
fixture, the styleguide. F3's bar is "the styleguide shows every token/component
in both themes"; the deterministic half of that is here -- one test per component
asserting the class is defined in ``components.css`` and rendered as a class
token in the styleguide -- plus a guard that every token the styleguide binds is
a token ``tokens.css`` actually declares. The half that needs a rendering engine
(the styles resolve, axe is clean) is the browser lane in ``test_browser.py``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.conf import settings
from django.template.loader import render_to_string

THEME_STATIC = Path(settings.BASE_DIR) / 'theme' / 'static' / 'theme'
THEME_TEMPLATES = Path(settings.BASE_DIR) / 'theme' / 'templates' / 'theme'

SPRITE_USE = '/static/theme/icons/lucide-sprite.svg#mf-icon-check'

# The component classes Phase F3 requires in components.css: the eleven named in
# frontend.md Phase F3's task list. One test per class, so a missing or renamed
# component names itself in the failure.
F3_COMPONENTS = (
    'mf-btn',
    'mf-field',
    'mf-alert',
    'mf-badge',
    'mf-card',
    'mf-table',
    'mf-modal',
    'mf-toast',
    'mf-skeleton',
    'mf-spinner',
    'mf-empty',
    'mf-toolbar',
    'mf-pagination',
    'mf-tabs',
    'mf-history__list',
    'mf-diff__content',
    'mf-public-hero',
    'mf-public-hero__copy',
    'mf-public-hero__art',
    'mf-public-illustration',
    'mf-public-feature-grid',
    'mf-public-feature',
    'mf-public-feature__icon',
    'mf-public-step-grid',
    'mf-public-step__number',
    'mf-public-deep-dive',
    'mf-public-component-preview',
    'mf-public-preview-field',
    'mf-public-cta',
    'mf-public-footer__columns',
    'mf-onboarding',
    'mf-onboarding__steps',
    'mf-onboarding__step',
    'mf-onboarding__status',
)

# A `var(--mf-...)` read, and a `--mf-...:` declaration. The declaration form
# needs the colon so a token used only as another token's value (an alias like
# `--mf-state-draft: var(--mf-color-neutral)`) is counted once, as declared.
VARIABLE_USE = re.compile(r'var\(\s*(--mf-[a-z0-9-]+)')
TOKEN_DECLARATION = re.compile(r'(--mf-[a-z0-9-]+)\s*:')


def _icon(**context: str) -> str:
    return render_to_string('theme/components/icon.html', context)


def _styleguide() -> str:
    return render_to_string('theme/styleguide.html')


def _class_tokens(html: str) -> set[str]:
    """Every whitespace-separated class token in a rendered document."""
    tokens: set[str] = set()
    for value in re.findall(r'class="([^"]*)"', html):
        tokens.update(value.split())
    return tokens


def _components_css() -> str:
    return (THEME_STATIC / 'css' / 'components.css').read_text(encoding='utf-8')


# --- icon.html (F2) ---------------------------------------------------------


def test_icon_renders_a_use_reference_into_the_sprite():
    html = _icon(name='check')
    assert f'<use href="{SPRITE_USE}">' in html
    assert 'class="mf-icon"' in html


def test_icon_without_a_label_is_hidden_from_assistive_tech():
    html = _icon(name='check')
    assert 'aria-hidden="true"' in html
    assert 'aria-label' not in html
    assert 'role="img"' not in html


def test_icon_with_a_label_exposes_that_name():
    html = _icon(name='check', label='Confirmed')
    assert 'role="img"' in html
    assert 'aria-label="Confirmed"' in html
    assert 'aria-hidden="true"' not in html


def test_extra_class_is_appended_after_the_base_class():
    html = _icon(name='check', extra_class='mf-icon--lg')
    assert 'class="mf-icon mf-icon--lg"' in html


# --- The F3 component layer -------------------------------------------------


@pytest.mark.parametrize('component', F3_COMPONENTS)
def test_components_css_defines_the_class(component: str):
    """Each F3 component exists as a base-class selector in ``components.css``.

    The negative lookahead keeps the match on the base class: ``.mf-btn`` must
    be a selector of its own, not merely the prefix of ``.mf-btn--primary``.
    """
    assert re.search(rf'\.{re.escape(component)}(?![\w-])', _components_css()), (
        f'components.css does not define .{component}'
    )


@pytest.mark.parametrize('component', F3_COMPONENTS)
def test_styleguide_renders_the_component(component: str):
    """The styleguide uses each component class as a standalone class token.

    This is the deterministic form of "the styleguide shows every component": if
    the class is not a class token on the page, the fixture does not render it.
    """
    assert component in _class_tokens(_styleguide()), (
        f'the styleguide does not render .{component}'
    )


def test_styleguide_binds_only_tokens_that_tokens_css_declares():
    """Every ``--mf-`` variable the styleguide reads is a declared token.

    The fixture reads the design system and nothing else, so a sample that
    referenced a token nobody declares would silently render unstyled. The bound
    set is read from the two styleguide templates, the declared set from
    ``tokens.css``, so neither side can drift without failing here.
    """
    used: set[str] = set()
    for name in ('styleguide.html', 'styleguide_section.html'):
        used.update(
            VARIABLE_USE.findall((THEME_TEMPLATES / name).read_text(encoding='utf-8'))
        )

    declared = set(
        TOKEN_DECLARATION.findall(
            (THEME_STATIC / 'css' / 'tokens.css').read_text(encoding='utf-8')
        )
    )

    assert used, 'expected the styleguide to bind at least one token'
    assert used <= declared, f'undeclared tokens: {sorted(used - declared)}'


# --- Phase F4 shared components and shell ------------------------------------


def test_status_badge_renders_state_class_and_visible_label():
    html = render_to_string(
        'theme/components/status_badge.html',
        {'state': 'reviewing', 'label': 'Reviewing'},
    )
    assert 'mf-badge mf-badge--reviewing' in html
    assert '>Reviewing<' in html


def test_status_badge_defaults_unset_state_to_draft():
    html = render_to_string('theme/components/status_badge.html', {'state': None})
    assert 'mf-badge mf-badge--draft' in html
    assert '>Draft<' in html


def test_status_badge_strips_spaces_from_state():
    html = render_to_string(
        'theme/components/status_badge.html',
        {'state': 'In progress', 'label': 'In progress'},
    )
    assert 'mf-badge mf-badge--inprogress' in html
    assert '>In progress<' in html


def test_card_renders_header_and_body():
    html = render_to_string(
        'theme/components/card.html',
        {'title': 'Chess notes', 'meta': 'Updated today', 'body': 'En passant'},
    )
    assert 'class="mf-card"' in html
    assert '<h2 class="mf-card__title">Chess notes</h2>' in html
    assert '<span class="mf-card__meta">Updated today</span>' in html
    assert 'En passant' in html


def test_empty_state_renders_title_body_and_cta():
    html = render_to_string(
        'theme/components/empty_state.html',
        {
            'title': 'No topics yet',
            'body': 'Add your first topic to start logging.',
            'action_url': '/new_topic/',
            'action_label': 'Add topic',
        },
    )
    assert 'class="mf-empty"' in html
    assert 'No topics yet' in html
    assert 'Add your first topic to start logging.' in html
    assert 'href="/new_topic/"' in html
    assert 'Add topic' in html


def test_page_header_renders_h1_and_action():
    html = render_to_string(
        'theme/components/page_header.html',
        {
            'title': 'Topics',
            'subtitle': 'All your learning logs',
            'action_url': '/new_topic/',
            'action_label': 'New topic',
            'action_icon': 'plus',
        },
    )
    assert '<h1 class="mf-page-header__title">Topics</h1>' in html
    assert 'All your learning logs' in html
    assert 'href="/new_topic/"' in html
    assert 'lucide-sprite.svg#mf-icon-plus' in html


def test_confirm_renders_native_dialog_with_post_form():
    html = render_to_string(
        'theme/components/confirm.html',
        {
            'id': 'delete-topic-dialog',
            'title': 'Delete topic?',
            'message': 'This removes all entries.',
            'action_url': '/delete_topic/1/',
            'confirm_label': 'Delete',
            'csrf_token': 'tok123',
        },
    )
    assert '<dialog class="mf-modal"' in html
    assert 'id="delete-topic-dialog"' in html
    assert 'method="post" action="/delete_topic/1/"' in html
    assert 'value="tok123"' in html
    assert 'Delete' in html


def test_messages_renders_django_messages_by_level():
    from django.contrib.messages.storage.base import Message

    html = render_to_string(
        'theme/components/messages.html',
        {
            'messages': [
                Message(level=25, message='Topic saved.'),
                Message(level=40, message='Upload failed.'),
            ]
        },
    )
    assert 'mf-toast--success' in html
    assert 'Topic saved.' in html
    assert 'mf-toast--danger' in html
    assert 'Upload failed.' in html
    assert 'data-toast-dismiss' in html


def test_footer_renders_landmark_and_links():
    html = render_to_string('theme/components/footer.html')
    assert '<footer class="mf-footer">' in html
    assert 'href="/"' in html
    assert 'href="/accounts/register/"' in html
    assert 'href="/accounts/login/"' in html
    assert 'Legal' not in html


def test_nav_renders_auth_states_and_aria_current():
    from types import SimpleNamespace

    anon_html = render_to_string(
        'theme/components/nav.html',
        {
            'user': SimpleNamespace(is_authenticated=False, username=''),
            'request': SimpleNamespace(
                resolver_match=SimpleNamespace(url_name='login')
            ),
            'csrf_token': 'tok',
        },
    )
    assert 'href="/accounts/login/"' in anon_html
    assert 'aria-current="page"' in anon_html
    assert 'Log out' not in anon_html

    auth_html = render_to_string(
        'theme/components/nav.html',
        {
            'user': SimpleNamespace(is_authenticated=True, username='alice'),
            'request': SimpleNamespace(
                resolver_match=SimpleNamespace(
                    namespace='learning_logs', url_name='topics'
                )
            ),
            'csrf_token': 'tok-auth',
        },
    )
    assert 'Hello, alice.' in auth_html
    assert 'method="post"' in auth_html
    assert 'value="tok-auth"' in auth_html
    assert 'aria-current="page"' in auth_html


def test_workspace_navigation_keeps_topics_active_on_nested_routes():
    from types import SimpleNamespace

    html = render_to_string(
        'theme/components/nav.html',
        {
            'user': SimpleNamespace(is_authenticated=True, username='alice'),
            'request': SimpleNamespace(
                resolver_match=SimpleNamespace(
                    namespace='learning_logs', url_name='topic'
                )
            ),
            'csrf_token': 'tok',
        },
    )
    assert 'href="/topics/"' in html
    assert 'aria-current="page"' in html
    assert 'href="/accounts/password_change/"' in html
    assert 'file-text' in html
    assert 'book-open' in html


def test_base_shell_places_skip_link_first_and_loads_main_js():
    from types import SimpleNamespace

    from django.test import RequestFactory

    html = render_to_string(
        'theme/base.html',
        {
            'user': SimpleNamespace(is_authenticated=False, username=''),
            'request': RequestFactory().get('/'),
            'messages': [],
        },
    )
    skip_pos = html.index('class="mf-skip-link"')
    nav_pos = html.index('<nav ')
    main_pos = html.index('<main id="main-content"')
    footer_pos = html.index('<footer ')
    assert skip_pos < nav_pos < main_pos < footer_pos
    assert '<script type="module" src="/static/theme/js/main.js"></script>' in html


# --- F4 surfaces name only classes the stylesheets define ---------------------
#
# Phase F5's ``test_surface_classes.py`` pins the auth/error surfaces and names
# Phase F4 as the owner of the shell's own classes ("covering those is the phase
# that adds them"). A class a template names but no stylesheet defines renders
# unstyled and fails silently: no exception, nothing for ruff, djlint, or axe to
# catch, because the surface is simply never applied. This pins the join in the
# deterministic lane so a renamed or mistyped class fails here, not in review.

F4_TEMPLATES = (
    THEME_TEMPLATES / 'base.html',
    *sorted((THEME_TEMPLATES / 'components').glob('*.html')),
)

# A class value may interpolate a BEM prefix (``mf-badge--{{ state }}``); that
# prefix is not statically checkable, so it is dropped rather than reported. A
# complete class token never ends in ``-``, and the rendered modifier is pinned
# by ``test_status_badge_renders_state_class_and_visible_label`` above.
_TEMPLATE_EXPR = re.compile(r'\{[%{].*?[%}]\}', re.DOTALL)


def _mf_classes_named_by_f4_templates() -> set[str]:
    """Every ``mf-*`` token the F4 templates put in a ``class`` attribute."""
    used: set[str] = set()
    for path in F4_TEMPLATES:
        for value in re.findall(r'class="([^"]*)"', path.read_text(encoding='utf-8')):
            for token in _TEMPLATE_EXPR.sub(' ', value).split():
                if token.startswith('mf-') and not token.endswith('-'):
                    used.add(token)
    return used


def _mf_classes_defined_in_css() -> set[str]:
    """Every ``mf-*`` class selector the authored stylesheets define."""
    defined: set[str] = set()
    for path in sorted((THEME_STATIC / 'css').glob('*.css')):
        defined.update(
            re.findall(r'\.(mf-[a-z0-9_-]+)', path.read_text(encoding='utf-8'))
        )
    return defined


def test_f4_templates_name_only_classes_the_stylesheets_define():
    used = _mf_classes_named_by_f4_templates()
    # A broken scan must fail here, not pass vacuously by finding nothing.
    assert used, 'the scan found no mf-* classes; the scan is broken, not the templates'
    undefined = sorted(used - _mf_classes_defined_in_css())
    assert not undefined, (
        'these mf-* classes are named by an F4 template but defined by no '
        f'stylesheet, so they style nothing: {undefined}'
    )
