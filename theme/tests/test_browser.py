"""Phase F2 browser lane: the acceptance bar only a real browser can settle.

frontend.md Phase F2 requires that "a test page renders an Inter heading, a
Lucide icon, and a token-colored button; no request leaves the origin at first
paint." The deterministic half (the rendered head references only same-origin
assets) is in ``test_assets.py``. These tests are the other half: the fixture
page rendered through Django, served to a real Chromium by the
``theme_test_page`` fixture, with the real stylesheets and the real font,
checked through the browser's own font and computed-style APIs plus axe-core.

Marked ``browser``. They skip, not fail, when Chromium is not installed.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.browser

# The accent token value from theme/static/theme/css/tokens.css, as the browser
# reports a computed background-color.
ACCENT_RGB = 'rgb(14, 116, 144)'


def test_test_page_has_no_axe_violations(theme_test_page, axe):
    results = axe.run(theme_test_page)
    assert results.violations_count == 0, '\n' + results.generate_report()


def test_heading_renders_in_the_self_hosted_inter(theme_test_page):
    theme_test_page.wait_for_function('() => document.fonts.ready.then(() => true)')

    family = theme_test_page.eval_on_selector(
        'h1', 'el => getComputedStyle(el).fontFamily'
    )
    assert 'Inter' in family
    assert (
        theme_test_page.evaluate('() => document.fonts.check(\'16px "Inter"\')')
        is True
    )


def test_button_takes_its_colour_from_the_accent_token(theme_test_page):
    colour = theme_test_page.eval_on_selector(
        '.mf-test-button', 'el => getComputedStyle(el).backgroundColor'
    )
    assert colour == ACCENT_RGB


def test_icon_is_referenced_from_the_local_sprite(theme_test_page):
    href = theme_test_page.eval_on_selector(
        'svg.mf-icon use', 'el => el.getAttribute("href")'
    )
    assert href == '/static/theme/icons/lucide-sprite.svg#mf-icon-check'
