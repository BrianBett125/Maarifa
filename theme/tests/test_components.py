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
