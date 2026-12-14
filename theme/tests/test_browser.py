"""Phase F2-F3 browser lane: the acceptance bar only a real browser can settle.

frontend.md Phase F2 requires that "a test page renders an Inter heading, a
Lucide icon, and a token-colored button; no request leaves the origin at first
paint." The deterministic half (the rendered head references only same-origin
assets) is in ``test_assets.py``. These tests are the other half: the fixture
page rendered through Django, served to a real Chromium by the
``theme_test_page`` fixture, with the real stylesheets and the real font,
checked through the browser's own font and computed-style APIs plus axe-core.

Phase F3 adds the styleguide as a second page in this lane: it is the design
system's own fixture, and F3 requires "axe reports 0 critical/serious on the
styleguide" in both themes. Because ``theme/styleguide.html`` renders a light
section and a dark section on the one page, a single axe pass covers both.

Marked ``browser``. They skip, not fail, when Chromium is not installed.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.browser

# The accent token value from theme/static/theme/css/tokens.css, as the browser
# reports a computed background-color: the light value, then the dark override.
ACCENT_RGB = 'rgb(14, 116, 144)'
DARK_ACCENT_RGB = 'rgb(125, 211, 252)'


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


def test_styleguide_has_no_axe_violations(styleguide_page, axe):
    results = axe.run(styleguide_page)
    assert results.violations_count == 0, '\n' + results.generate_report()


def test_styleguide_renders_a_light_and_a_dark_panel(styleguide_page):
    assert styleguide_page.locator('.sg-theme[data-theme="light"]').count() == 1
    assert styleguide_page.locator('.sg-theme[data-theme="dark"]').count() == 1


def test_styleguide_accent_token_resolves_in_both_themes(styleguide_page):
    """The same class must paint the light accent in the light panel and the
    dark accent in the dark panel. One class reading two values is the proof
    that ``data-theme`` re-themes a subtree through custom-property inheritance,
    not a coincidence of two hard-coded rules.
    """
    light = styleguide_page.eval_on_selector(
        '[data-theme="light"] .sg-c-accent',
        'el => getComputedStyle(el).backgroundColor',
    )
    dark = styleguide_page.eval_on_selector(
        '[data-theme="dark"] .sg-c-accent',
        'el => getComputedStyle(el).backgroundColor',
    )
    assert light == ACCENT_RGB
    assert dark == DARK_ACCENT_RGB


def test_styleguide_background_flips_with_the_theme(styleguide_page):
    """The panel backgrounds are the two ``--mf-color-bg`` values, so the dark
    override reaches the whole subtree (backgrounds, text, borders), not just
    the one token the accent test checks.
    """
    light_bg = styleguide_page.eval_on_selector(
        '[data-theme="light"].sg-theme',
        'el => getComputedStyle(el).backgroundColor',
    )
    dark_bg = styleguide_page.eval_on_selector(
        '[data-theme="dark"].sg-theme',
        'el => getComputedStyle(el).backgroundColor',
    )
    assert light_bg == 'rgb(247, 248, 247)'  # --mf-color-bg, light
    assert dark_bg == 'rgb(11, 18, 32)'  # --mf-color-bg, dark


def test_app_shell_has_no_axe_violations(app_shell_page, axe):
    results = axe.run(app_shell_page)
    assert results.violations_count == 0, '\n' + results.generate_report()


def test_skip_link_is_first_in_tab_order(app_shell_page):
    app_shell_page.keyboard.press('Tab')
    active = app_shell_page.evaluate(
        '() => ({ cls: document.activeElement.className, href: document.activeElement.getAttribute("href") })'
    )
    assert 'mf-skip-link' in active['cls']
    assert active['href'] == '#main-content'


def test_toast_dismiss_removes_toast_and_moves_focus_to_main(app_shell_page):
    dismiss = app_shell_page.locator('[data-toast-dismiss]')
    assert dismiss.count() == 1
    dismiss.click()
    assert app_shell_page.locator('[data-toast-item]').count() == 0
    assert app_shell_page.evaluate('() => document.activeElement.id') == 'main-content'


def test_confirm_dialog_opens_resets_defaults_and_restores_focus(page):
    from django.template import engines
    from django.test import RequestFactory

    from theme.tests.conftest import _serve_theme_page

    request = RequestFactory().get('/')
    tmpl = (
        '{% extends "theme/base.html" %}'
        '{% block page_header %}'
        '{% include "theme/components/page_header.html" with title="Confirm test" only %}'
        '{% endblock page_header %}'
        '{% block content %}'
        '<button type="button" id="btn-custom" data-confirm-trigger '
        'data-confirm-message="Custom prompt" data-confirm-action="/custom/">Custom</button>'
        '<button type="button" id="btn-default" data-confirm-trigger>Default</button>'
        '{% include "theme/components/confirm.html" with csrf_token="t" message="Default prompt" action_url="/default/" only %}'
        '{% endblock content %}'
    )
    html = engines['django'].from_string(tmpl).render(
        {'user': type('U', (), {'is_authenticated': False, 'username': ''})(), 'request': request, 'messages': []},
        request=request,
    )
    _serve_theme_page(page, html)

    # Scope the dialog's own hooks to the dialog: a trigger carries
    # `data-confirm-message`/`data-confirm-action` as the override *values*, so a
    # document-wide selector would match the trigger and the dialog's <p> both.
    dialog = page.locator('[data-confirm-dialog]')
    dialog_message = dialog.locator('[data-confirm-message]')
    dialog_form = dialog.locator('[data-confirm-form]')

    page.locator('#btn-custom').click()
    assert dialog.evaluate('d => d.open') is True
    assert dialog_message.text_content() == 'Custom prompt'
    assert dialog_form.get_attribute('action') == '/custom/'

    page.locator('[data-confirm-cancel]').click()
    assert dialog.evaluate('d => d.open') is False
    assert page.evaluate('() => document.activeElement.id') == 'btn-custom'

    page.locator('#btn-default').click()
    assert dialog_message.text_content() == 'Default prompt'
    assert dialog_form.get_attribute('action') == '/default/'

