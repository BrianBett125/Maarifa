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

from types import SimpleNamespace

import pytest
from django.template.loader import render_to_string

pytestmark = pytest.mark.browser

# The accent token value from theme/static/theme/css/tokens.css, as the browser
# reports a computed background-color: the light value, then the dark override.
ACCENT_RGB = 'rgb(35, 107, 69)'
DARK_ACCENT_RGB = 'rgb(135, 199, 146)'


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
    """The panel backgrounds are the two ``--color-surface-alt`` values, so the dark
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
    assert light_bg == 'rgb(237, 243, 237)'  # --color-surface-alt, light
    assert dark_bg == 'rgb(14, 27, 19)'  # --color-surface-alt, dark


@pytest.mark.parametrize(('width', 'column_count'), [(320, 1), (375, 1), (768, 1), (1280, 2), (1440, 2)])
def test_version_diff_uses_columns_on_wide_screens_and_stacks_on_mobile(styleguide_page, width, column_count):
    diff = styleguide_page.locator('.mf-diff__columns').first
    styleguide_page.set_viewport_size({'width': width, 'height': 812})
    columns = diff.evaluate('el => getComputedStyle(el).gridTemplateColumns')
    assert len(columns.split()) == column_count
    assert diff.evaluate('el => el.scrollWidth <= el.clientWidth')


def test_app_shell_has_no_axe_violations(app_shell_page, axe):
    results = axe.run(app_shell_page)
    assert results.violations_count == 0, '\n' + results.generate_report()


def test_command_palette_keyboard_and_axe(palette_page, axe):
    palette_page.keyboard.press('Control+k')
    dialog = palette_page.locator('[data-palette]')
    assert dialog.evaluate('(el) => el.open')
    assert palette_page.locator('#palette-query').evaluate('(el) => el === document.activeElement')
    palette_page.keyboard.press('ArrowDown')
    assert palette_page.locator('#palette-query').get_attribute('aria-activedescendant') == 'palette-action-new-topic'
    palette_page.keyboard.press('ArrowDown')
    assert palette_page.locator('#palette-query').get_attribute('aria-activedescendant') == 'palette-action-topics'
    assert palette_page.locator('#palette-action-topics').get_attribute('aria-selected') == 'true'
    palette_page.keyboard.press('Escape')
    assert not dialog.evaluate('(el) => el.open')
    palette_page.keyboard.press('/')
    assert dialog.evaluate('(el) => el.open')
    results = axe.run(palette_page)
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


def test_footer_reaches_the_viewport_bottom_on_a_short_page(app_shell_page):
    """The shell is a flex column at ``min-height: 100vh`` with the main region
    absorbing the slack, so a page whose body is one line still ends with the
    footer on the bottom edge instead of leaving it stranded mid-screen. The
    fixture page is exactly that case: a page header and one paragraph.
    """
    metrics = app_shell_page.evaluate(
        '() => ({'
        " footer: document.querySelector('.mf-footer')"
        '.getBoundingClientRect().bottom,'
        ' viewport: document.documentElement.clientHeight,'
        ' body: document.body.getBoundingClientRect().bottom,'
        '})'
    )
    assert metrics['body'] >= metrics['viewport'], (
        f"the shell is shorter than the viewport: the body ends at "
        f"{metrics['body']:.1f}px, the viewport is {metrics['viewport']}px tall"
    )
    assert abs(metrics['footer'] - metrics['viewport']) <= 1, (
        f"the footer does not reach the viewport bottom: it ends at "
        f"{metrics['footer']:.1f}px in a {metrics['viewport']}px viewport"
    )


def test_delete_event_shows_undo_toast_and_posts_its_form(app_shell_page):
    """The HTMX event creates the accessible temporary undo action."""
    app_shell_page.evaluate("""() => document.body.dispatchEvent(new CustomEvent(
      'item-deleted', {detail: {
        undoUrl: '/trash/topic/1/restore/', label: 'Topic moved to trash.',
        undoLabel: 'Undo', dismissLabel: 'Dismiss notification', regionLabel: 'Notifications'
      }}
    ))""")
    toast = app_shell_page.locator('.mf-trash-undo-toast')
    toast.wait_for()
    assert toast.get_by_role('button', name='Undo').is_visible()
    assert toast.locator('form').get_attribute('action') == '/trash/topic/1/restore/'
    app_shell_page.evaluate("""() => document.querySelector('.mf-trash-undo-toast form')
      .addEventListener('submit', event => { event.preventDefault(); event.currentTarget.dataset.submitted = 'true'; })""")
    toast.get_by_role('button', name='Undo').click()
    assert toast.locator('form').get_attribute('data-submitted') == 'true'


def test_trash_screen_has_no_axe_violations(trash_page, axe):
    results = axe.run(trash_page)
    assert results.violations_count == 0, '\n' + results.generate_report()


@pytest.mark.parametrize('width', [320, 375, 768, 1280, 1440])
def test_trash_screen_fits_supported_viewports(trash_page, width):
    trash_page.set_viewport_size({'width': width, 'height': 900})
    metrics = trash_page.evaluate(
        '() => ({scroll: document.documentElement.scrollWidth, width: window.innerWidth})'
    )
    assert metrics['scroll'] <= metrics['width'], (
        f'trash overflows at {width}px: scroll width {metrics["scroll"]}'
    )


def test_collections_tree_and_bookmark_toggle_work_in_browser(page):
    """The real collection and bookmark fragments work with keyboard and HTMX."""
    class Children:
        def __init__(self, items):
            self.items = items

        def all(self):
            return self.items

    child = SimpleNamespace(id=2, name='Nested', children=Children([]))
    root = SimpleNamespace(id=1, name='Study', children=Children([child]))
    tree = render_to_string(
        'learning_logs/fragments/_collection_node.html',
        {'node': root, 'all_collections': [root, child]},
    )
    bookmark = render_to_string(
        'learning_logs/fragments/_bookmark_button.html',
        {'kind': 'topic', 'object_id': 42, 'bookmarked': False},
    )
    html = f'''<!doctype html>
      <html><head><script defer src="/static/theme/vendor/htmx/htmx.min.js"></script></head>
      <body><main><h1>Collections</h1><ul class="mf-collection-tree">{tree}</ul>
      <h2>Bookmark</h2><div id="bookmark-control">{bookmark}</div></main></body></html>'''
    from theme.tests.conftest import _serve_theme_page
    _serve_theme_page(page, html)

    bookmark_state = {'bookmarked': False}

    def toggle_bookmark(route):
        bookmark_state['bookmarked'] = not bookmark_state['bookmarked']
        response = render_to_string(
            'learning_logs/fragments/_bookmark_button.html',
            {
                'kind': 'topic', 'object_id': 42,
                'bookmarked': bookmark_state['bookmarked'],
            },
        )
        route.fulfill(status=200, content_type='text/html', body=response)

    page.route('**/bookmarks/topic/42/toggle/', toggle_bookmark)
    page.evaluate("""() => {
      window.bookmarkSettles = 0;
      document.body.addEventListener('htmx:afterSettle', () => {
        window.bookmarkSettles += 1;
      });
    }""")

    root_summary = page.get_by_role('link', name='Study')
    assert root_summary.is_visible()
    assert page.get_by_role('link', name='Nested').is_visible()
    assert page.get_by_role('button', name='Move up').count() == 2
    assert page.get_by_role('button', name='Move down').count() == 2

    button = page.get_by_role('button', name='Bookmark')
    assert button.get_attribute('aria-pressed') == 'false'
    with page.expect_response('**/bookmarks/topic/42/toggle/'):
        button.click()
    bookmarked = page.get_by_role('button', name='Remove bookmark')
    bookmarked.wait_for()
    page.wait_for_function('() => window.bookmarkSettles >= 1')
    assert bookmarked.get_attribute('aria-pressed') == 'true'
    with page.expect_response('**/bookmarks/topic/42/toggle/'):
        bookmarked.click()
    unbookmarked = page.get_by_role('button', name='Bookmark')
    unbookmarked.wait_for()
    page.wait_for_function('() => window.bookmarkSettles >= 2')
    page.wait_for_function(
        "() => document.querySelector('#bookmark-control button')?.getAttribute('aria-pressed') === 'false'"
    )
    assert unbookmarked.get_attribute('aria-pressed') == 'false'


# --- Phase F6: the public hero, in the browser --------------------------------


def _parse_rgb(value):
    """``rgb(r, g, b)`` / ``rgba(r, g, b, a)`` -> ``(r, g, b)``."""
    inner = value[value.index('(') + 1 : value.index(')')]
    return tuple(int(round(float(part))) for part in inner.split(',')[:3])


def _relative_luminance(rgb):
    def channel(component):
        component /= 255
        return (
            component / 12.92
            if component <= 0.03928
            else ((component + 0.055) / 1.055) ** 2.4
        )

    red, green, blue = rgb
    return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)


def _contrast_ratio(foreground, background):
    lighter, darker = sorted(
        (_relative_luminance(foreground), _relative_luminance(background)),
        reverse=True,
    )
    return (lighter + 0.05) / (darker + 0.05)


# Walks up from an element to the first ancestor with a painted background, and
# returns that background with the element's own ink: the ratio the browser
# actually composites.
#
# Ink is read from what the element actually paints. A text or icon element
# paints with `color`, but an SVG shape paints with its `stroke` (or `fill`
# when there is no stroke) -- and `getComputedStyle` resolves `currentColor`
# to the used colour, so a stroke hard-coded to one hex value shows up here as
# itself, which is what catches a mark that cannot follow the theme. Reading
# `color` on the mark's `<svg>` instead would report the inherited colour and
# pass no matter what the paths are painted with.
_EFFECTIVE_INK = """
(selector) => {
  const element = document.querySelector(selector);
  if (!element) return null;
  const style = getComputedStyle(element);
  const SHAPES = ['PATH', 'CIRCLE', 'RECT', 'LINE', 'POLYLINE', 'POLYGON', 'ELLIPSE'];
  // SVG elements report `tagName` in its authored case (lowercase 'path'),
  // unlike HTML elements which report uppercase, so normalise before matching.
  const ink = SHAPES.includes(element.tagName.toUpperCase())
    ? (style.stroke && style.stroke !== 'none' ? style.stroke : style.fill)
    : style.color;
  let node = element;
  let background = 'rgba(0, 0, 0, 0)';
  while (node) {
    const painted = getComputedStyle(node).backgroundColor;
    if (painted !== 'rgba(0, 0, 0, 0)') {
      background = painted;
      break;
    }
    node = node.parentElement;
  }
  return { ink, background };
}
"""


@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize(
    'selector',
    [
        '.mf-public-hero h1',
        '.mf-public-illustration__icon svg',
        '.mf-nav__mark path',
    ],
)
def test_home_hero_ink_meets_contrast(home_page, theme, selector):
    """The public page's hero and navigation identity stay legible in both
    themes. The hero surface, mark, headings, and icons all resolve through
    semantic tokens rather than the old hard-coded mark colour.
    """
    home_page.evaluate(
        "theme => document.documentElement.setAttribute('data-theme', theme)",
        theme,
    )
    measured = home_page.evaluate(_EFFECTIVE_INK, selector)
    assert measured is not None, f'{selector} did not render'
    ratio = _contrast_ratio(
        _parse_rgb(measured['ink']), _parse_rgb(measured['background'])
    )
    assert ratio >= 4.5, (
        f'{selector} in the {theme} theme is {ratio:.2f}:1 '
        f"({measured['ink']} on {measured['background']}), below 4.5:1"
    )


def test_home_hero_has_no_axe_violations(home_page, axe):
    results = axe.run(home_page)
    assert results.violations_count == 0, '\n' + results.generate_report()


@pytest.mark.parametrize('width', [360, 768, 1024, 1280])
@pytest.mark.responsive
def test_home_hero_fits_common_viewport_widths(home_page, width):
    """The public hero stays inside the viewport from a narrow phone through desktop."""
    home_page.set_viewport_size({'width': width, 'height': 800})
    overflow = home_page.evaluate(
        '() => document.documentElement.scrollWidth - window.innerWidth'
    )
    assert overflow <= 0, f'home page overflows by {overflow}px at {width}px'


@pytest.mark.responsive
def test_home_page_fits_320px_pseudo_locale(home_page):
    """Long accented pseudo-translations must not create page-level overflow."""
    home_page.set_viewport_size({'width': 320, 'height': 812})
    home_page.evaluate("""() => {
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      const nodes = [];
      while (walker.nextNode()) {
        if (walker.currentNode.textContent.trim()) nodes.push(walker.currentNode);
      }
      for (const node of nodes) {
        const original = node.textContent.trim();
        node.textContent = `Áá ${original} é`;
      }
    }""")
    overflow = home_page.evaluate(
        '() => document.documentElement.scrollWidth - window.innerWidth'
    )
    offenders = home_page.evaluate("""() => [...document.querySelectorAll('body *')]
      .map(el => ({tag: el.tagName, className: String(el.className).slice(0, 80),
        right: Math.round(el.getBoundingClientRect().right)}))
      .filter(el => el.right > window.innerWidth + 2)
      .slice(0, 8)""")
    assert overflow <= 0, (
        f'home page overflows by {overflow}px with pseudo-localized text: {offenders}'
    )


@pytest.mark.parametrize('width', [360, 768, 1024, 1280])
@pytest.mark.responsive
def test_topics_table_adapts_without_page_horizontal_overflow(table_page, width):
    """The list becomes stacked cards on phones and remains contained on wider screens."""
    table_page.set_viewport_size({'width': width, 'height': 800})
    table_page.evaluate(
        '() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))'
    )
    overflow = table_page.evaluate(
        '() => document.documentElement.scrollWidth - window.innerWidth'
    )
    assert overflow <= 0, f'topics list overflows by {overflow}px at {width}px'

    topic = table_page.locator('.mf-table__topic').first
    display = topic.evaluate('el => getComputedStyle(el).display')
    if width < 768:
        assert display == 'flex', 'topic row did not collapse into the mobile card layout'
    else:
        assert display == 'table-cell', 'desktop topic row should remain a table'


@pytest.mark.parametrize('width', [375, 768, 991])
@pytest.mark.responsive
def test_workspace_drawer_opens_closes_and_returns_focus(table_page, width):
    table_page.set_viewport_size({'width': width, 'height': 812})
    toggle = table_page.locator('[data-nav-toggle]')
    sidebar = table_page.locator('#workspace-navigation')
    backdrop = table_page.locator('[data-nav-backdrop]')
    table_page.wait_for_function(
        "() => document.querySelector('#workspace-navigation')?.getAttribute('aria-hidden') === 'true'"
    )

    assert toggle.get_attribute('aria-expanded') == 'false'
    assert sidebar.get_attribute('aria-hidden') == 'true'
    toggle.click()
    assert toggle.get_attribute('aria-expanded') == 'true'
    assert sidebar.get_attribute('aria-hidden') == 'false'
    assert backdrop.is_visible()

    table_page.keyboard.press('Escape')
    assert toggle.get_attribute('aria-expanded') == 'false'
    assert table_page.evaluate('() => document.activeElement === document.querySelector("[data-nav-toggle]")')

    toggle.click()
    backdrop.click(position={'x': 370, 'y': 400})
    assert toggle.get_attribute('aria-expanded') == 'false'


def test_topics_index_template_has_no_axe_violations(table_page, axe):
    table_page.evaluate('() => document.fonts.ready')
    table_page.evaluate(
        '() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))'
    )
    results = axe.run(table_page)
    assert results.violations_count == 0, '\n' + results.generate_report()
    table_page.locator('html').evaluate(
        '(element) => element.setAttribute("data-theme", "dark")'
    )
    table_page.evaluate(
        '() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))'
    )
    results = axe.run(table_page)
    assert results.violations_count == 0, '\n' + results.generate_report()
    table_page.locator('html').evaluate(
        '(element) => element.removeAttribute("data-theme")'
    )
    table_page.evaluate(
        '() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))'
    )


def test_topics_htmx_history_and_no_js_fallback(table_page, _browser, axe):
    """The real controls issue GET requests, preserve URLs, and work without JS."""
    from urllib.parse import parse_qs, urlparse

    initial_html = table_page.content()
    hx_requests = []

    def response_for_list(route):
        request = route.request
        query = parse_qs(urlparse(request.url).query)
        if request.headers.get('hx-request') == 'true':
            hx_requests.append(request.headers)
            q = query.get('q', [''])[0]
            sort = query.get('sort', [''])[0]
            direction = query.get('dir', ['asc'])[0]
            body = (
                '<div class="mf-toolbar">'
                '<p class="mf-toolbar__summary" data-autofocus tabindex="-1">'
                'Updated topics</p>'
                '<form action="/topics/" method="get" hx-get="/topics/" '
                'hx-target="#topics-list" '
                'hx-swap="innerHTML" hx-push-url="true">'
                f'<input id="topics-search" name="q" type="search" value="{q}">'
                '<select id="topics-sort" name="sort">'
                f'<option value=""{" selected" if not sort else ""}>Date added</option>'
                f'<option value="text"{" selected" if sort == "text" else ""}>Name</option>'
                '<option value="status">Status</option><option value="updated">Last activity</option>'
                '</select><select id="topics-direction" name="dir">'
                f'<option value="asc"{" selected" if direction == "asc" else ""}>Ascending</option>'
                f'<option value="desc"{" selected" if direction == "desc" else ""}>Descending</option>'
                '</select><input type="hidden" name="per_page" value="20">'
                '<button type="submit">Apply</button></form></div>'
                '<p class="filtered-results">'
                f'{"Filtered topics: Astronomy" if q == "astro" else "All topics"}'
                '</p>'
            )
            route.fulfill(status=200, content_type='text/html', body=body)
        else:
            route.fulfill(status=200, content_type='text/html', body=initial_html)

    table_page.route('**/topics/**', response_for_list)
    results = axe.run(table_page)
    assert results.violations_count == 0, '\n' + results.generate_report()

    table_page.locator('#topics-sort').select_option('text')
    table_page.locator('#topics-direction').select_option('desc')
    table_page.get_by_role('button', name='Apply').click()
    table_page.wait_for_function(
        '() => new URL(location.href).searchParams.get("dir") === "desc"'
    )
    table_page.locator('#topics-search').fill('astro')
    table_page.get_by_role('button', name='Apply').click()
    table_page.wait_for_function(
        '() => new URL(location.href).searchParams.get("q") === "astro"'
    )
    assert 'Astronomy' in table_page.locator('#topics-list').inner_text()
    assert table_page.evaluate(
        'document.activeElement.hasAttribute("data-autofocus")'
    )
    assert hx_requests and all(
        request.get('x-csrftoken') is not None for request in hx_requests
    )

    table_page.go_back()
    table_page.wait_for_function(
        '() => new URL(location.href).searchParams.get("q") === ""'
    )
    assert table_page.evaluate(
        'new URL(location.href).searchParams.get("dir") === "desc"'
    )
    assert 'All topics' in table_page.locator('#topics-list').inner_text()
    table_page.go_forward()
    table_page.wait_for_function(
        '() => new URL(location.href).searchParams.get("q") === "astro"'
    )
    assert 'Astronomy' in table_page.locator('#topics-list').inner_text()

    for width in (360, 768, 1024, 1280):
        table_page.set_viewport_size({'width': width, 'height': 812})
        table_page.evaluate(
            '() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))'
        )
        overflow = table_page.evaluate(
            '() => document.documentElement.scrollWidth - window.innerWidth'
        )
        assert overflow <= 0, f'topics overflow by {overflow}px at {width}px'

    no_js_context = _browser.new_context(java_script_enabled=False)
    no_js_page = no_js_context.new_page()
    from theme.tests.conftest import _serve_theme_page

    _serve_theme_page(no_js_page, initial_html)
    full_requests = []

    def no_js_response(route):
        full_requests.append(route.request.url)
        route.fulfill(
            status=200,
            content_type='text/html',
            body=(
                '<!doctype html><html><body><main id="main-content">'
                '<div id="topics-list">Filtered topics: Astronomy</div>'
                '</main></body></html>'
            ),
        )

    no_js_page.route('**/topics/**', no_js_response)
    no_js_page.locator('#topics-search').fill('astro')
    no_js_page.get_by_role('button', name='Apply').click()
    no_js_page.wait_for_function(
        '() => new URL(location.href).searchParams.get("q") === "astro"'
    )
    assert full_requests and 'Astronomy' in no_js_page.locator('#topics-list').inner_text()
    no_js_context.close()


def test_topic_capture_surfaces_have_no_axe_violations(topic_capture_page, axe):
    results = axe.run(topic_capture_page)
    assert results.violations_count == 0, '\n' + results.generate_report()


def test_tag_chip_input_is_keyboard_operable_and_announced(tag_input_page, axe):
    suggestions = []

    def suggest(route):
        suggestions.append(route.request.url)
        route.fulfill(
            status=200,
            content_type='text/html',
            body='<option value="Swahili"></option>',
        )

    tag_input_page.route('**/tags/suggest/**', suggest)
    tag_input = tag_input_page.get_by_label('Tags', exact=True)
    assert tag_input_page.locator('[data-tag-chip]').count() == 1, tag_input_page.content()
    assert tag_input_page.locator('input[type="hidden"][name="tag_names"]').count() == 1, tag_input_page.content()
    tag_input.fill('Swahili')
    tag_input_page.locator('#new-topic-tags-suggestions option').wait_for(state='attached')
    assert suggestions and 'q=Swahili' in suggestions[0]
    tag_input.press('Enter')
    assert tag_input_page.get_by_text('Swahili', exact=True).is_visible()
    assert tag_input_page.locator('input[type="hidden"][name="tag_names"]').input_value() == '["Python","Swahili"]'
    assert tag_input_page.locator('[data-tag-announcement]').inner_text() == 'Added Swahili.'
    tag_input.press('Backspace')
    assert not tag_input_page.get_by_text('Swahili', exact=True).count()
    results = axe.run(tag_input_page)
    assert results.violations_count == 0, '\n' + results.generate_report()
    tag_input_page.locator('html').evaluate(
        '(element) => element.setAttribute("data-theme", "dark")'
    )
    # Theme tokens update immediately, but component color transitions take
    # 120ms. axe otherwise samples the blended colors and reports false
    # contrast violations while the theme is still moving between palettes.
    tag_input_page.evaluate(
        '() => Promise.all(document.getAnimations().map(animation => '
        'animation.finished.catch(() => {})))'
    )
    results = axe.run(tag_input_page)
    assert results.violations_count == 0, '\n' + results.generate_report()


def test_tag_management_has_no_axe_violations(tag_management_page, axe):
    results = axe.run(tag_management_page)
    assert results.violations_count == 0, '\n' + results.generate_report()


@pytest.mark.responsive
@pytest.mark.parametrize('width', [360, 768, 1024, 1280])
def test_tag_management_fits_supported_viewports(tag_management_page, width):
    tag_management_page.set_viewport_size({'width': width, 'height': 900})
    assert tag_management_page.evaluate(
        '() => document.documentElement.scrollWidth <= window.innerWidth'
    )


@pytest.mark.responsive
@pytest.mark.parametrize('width', [360, 768, 1024, 1280])
def test_tag_input_fits_supported_viewports(tag_input_page, width):
    tag_input_page.set_viewport_size({'width': width, 'height': 900})
    assert tag_input_page.evaluate(
        '() => document.documentElement.scrollWidth <= window.innerWidth'
    )


def test_entry_editor_surfaces_have_no_axe_violations(entry_editor_page, axe):
    results = axe.run(entry_editor_page)
    assert results.violations_count == 0, '\n' + results.generate_report()


def test_topic_lifecycle_controls_have_no_axe_violations(topic_lifecycle_page, axe):
    results = axe.run(topic_lifecycle_page)
    assert results.violations_count == 0, '\n' + results.generate_report()
    topic_lifecycle_page.locator('html').evaluate(
        '(element) => element.setAttribute("data-theme", "dark")'
    )
    topic_lifecycle_page.evaluate(
        '() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))'
    )
    results = axe.run(topic_lifecycle_page)
    assert results.violations_count == 0, '\n' + results.generate_report()


@pytest.mark.responsive
def test_topic_lifecycle_controls_fit_a_mobile_viewport(topic_lifecycle_page):
    assert topic_lifecycle_page.evaluate(
        '() => document.documentElement.scrollWidth <= window.innerWidth'
    )


def test_topic_delete_confirmation_focuses_the_page_heading(topic_capture_page):
    heading = topic_capture_page.locator('#delete-topic-heading')
    if heading.count():
        assert topic_capture_page.evaluate(
            '() => document.activeElement.id'
        ) == 'delete-topic-heading'


def test_sticky_table_header_paints_above_a_scrolled_row_action(table_page):
    """§6.4: the sticky column header must win the paint order over a row's
    action button. The button is raised (`z-index: 1`) so it stays clickable
    above the stretched row link, and the header used to share that value, so
    the two tied: a row scrolled up under the header showed its button through
    it. `elementFromPoint` reads the top-most element at the overlap, which is
    what the user actually sees.
    """
    band = table_page.locator('.mf-table thead th').first.bounding_box()['height']

    table_page.set_viewport_size({'width': 1280, 'height': 720})
    button = table_page.locator('.mf-table__actions-cell .mf-btn').nth(7)
    # Put a middle row directly beneath the sticky header. Using its document
    # coordinate avoids `scroll_into_view_if_needed` aligning the last row at
    # the bottom of the viewport, where there may be no remaining scroll room.
    table_page.evaluate(
        '(element) => window.scrollBy({top: element.getBoundingClientRect().top - 8, behavior: "instant"})',
        button.element_handle(),
    )
    table_page.wait_for_timeout(50)

    box = button.bounding_box()
    assert 0 <= box['y'] < band, (
        f'test premise failed: the button top ({box["y"]:.1f}px) is not under '
        f'the {band:.1f}px header band'
    )

    top_is_header = table_page.evaluate(
        '({x, y}) => {'
        ' const el = document.elementFromPoint(x, y);'
        " return !!(el && el.closest('thead'));"
        '}',
        {'x': box['x'] + box['width'] / 2, 'y': box['y'] + 4},
    )
    assert top_is_header is True, (
        'a scrolled row action button painted over the sticky column header'
    )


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


def test_entry_editor_offers_and_restores_a_local_draft(entry_editor_visual_page):
    root = entry_editor_visual_page.locator('[data-draft-form]')
    draft_key = root.get_attribute('data-draft-key')
    entry_editor_visual_page.evaluate(
        """key => localStorage.setItem(`mf:draft:${key}`, JSON.stringify({
          body: 'Restored browser draft', title: 'Saved title', savedAt: Date.now() + 1000
        }))""",
        draft_key,
    )
    entry_editor_visual_page.reload()
    entry_editor_visual_page.get_by_role('button', name='Restore').click()
    assert entry_editor_visual_page.locator('#id_body_markdown').input_value() == 'Restored browser draft'
    assert entry_editor_visual_page.locator('#id_title').input_value() == 'Saved title'


def test_logout_clears_all_local_drafts(entry_editor_visual_page):
    entry_editor_visual_page.evaluate("""() => {
      localStorage.setItem('mf:draft:entry:one', '{}');
      localStorage.setItem('mf:draft:entry:two', '{}');
      document.querySelector('[data-clear-drafts]').dispatchEvent(
        new Event('submit', { bubbles: true, cancelable: true })
      );
    }""")
    assert entry_editor_visual_page.evaluate(
        "() => Object.keys(localStorage).filter(key => key.startsWith('mf:draft:')).length"
    ) == 0


def test_anonymous_theme_preference_loads_from_local_storage_and_toggles(home_page):
    home_page.evaluate("() => localStorage.setItem('mf:theme', 'dark')")
    home_page.reload()
    assert home_page.locator('html').get_attribute('data-theme') == 'dark'
    home_page.locator('[data-theme-toggle]').click()
    assert home_page.locator('html').get_attribute('data-theme-preference') == 'system'
    assert home_page.evaluate("() => localStorage.getItem('mf:theme')") == 'system'


def test_authenticated_theme_toggle_persists_through_htmx(entry_editor_visual_page):
    entry_editor_visual_page.route(
        '**/settings/theme/',
        lambda route: route.fulfill(
            status=204,
            headers={'HX-Trigger': '{"theme-changed":{"theme":"light"}}'},
        ),
    )
    entry_editor_visual_page.locator('[data-theme-toggle]').click()
    entry_editor_visual_page.wait_for_function(
        "() => document.documentElement.dataset.themePreference === 'light'"
    )
    assert entry_editor_visual_page.locator('html').get_attribute('data-theme') == 'light'

