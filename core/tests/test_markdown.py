"""Phase 13 gate tests: the Markdown render + sanitize pipeline.

Two acceptance criteria drive this suite (plan Phase 13): an XSS payload in
Markdown is inert in the output, and the same input renders deterministically.
The XSS cases are the phase's reason to exist -- Python-Markdown passes raw HTML
through unchanged, so the sanitizer is what stands between a user's Markdown and
stored XSS.

The read path is tested too: ``core.config.render_markdown`` renders with the
flavor the ``editor.markdown_flavor`` Setting names, so flipping the row changes
the output with no deploy, and an unknown flavor degrades to the default rather
than raising.
"""

import pytest
from django.core.cache import cache
from django.test import override_settings

from core import audit, rendering
from core.config import MARKDOWN_FLAVOR_KEY, markdown_flavor, render_markdown
from core.models import Setting
from core.rendering import MarkdownFlavor
from core.values import ValueType

pytestmark = pytest.mark.django_db

_CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'core-markdown-tests',
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    """Run each test on a private in-process cache (the flavor row is cached)."""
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


def set_flavor(value):
    """Point the ``editor.markdown_flavor`` row at ``value`` (invalid allowed)."""
    Setting.objects.update_or_create(
        key=MARKDOWN_FLAVOR_KEY,
        scope_type='global',
        scope_id=None,
        defaults={'value': value, 'value_type': ValueType.STR},
    )


# --- XSS: the payload must not survive as executable markup -----------------

XSS_PAYLOADS = [
    '<script>alert(1)</script>',
    '<img src=x onerror=alert(1)>',
    '<svg/onload=alert(1)>',
    '<iframe src="https://evil.example"></iframe>',
    '<style>body{background:url(javascript:alert(1))}</style>',
    '<a href="javascript:alert(1)">click</a>',
    '<a href="data:text/html,<script>alert(1)</script>">click</a>',
    '<div onmouseover="alert(1)">hover</div>',
    '<body onload=alert(1)>',
    '<object data="data:text/html,<script>alert(1)</script>"></object>',
]

_DANGEROUS_SUBSTRINGS = (
    '<script',
    '<iframe',
    '<object',
    'onerror',
    'onload',
    'onmouseover',
    'javascript:',
    'data:text/html',
)


@pytest.mark.parametrize('payload', XSS_PAYLOADS)
def test_xss_payload_is_inert_in_the_rendered_html(payload):
    html = render_markdown(payload)
    lowered = html.lower()
    for needle in _DANGEROUS_SUBSTRINGS:
        assert needle not in lowered, f'{needle!r} survived in {html!r}'


def test_script_content_is_dropped_not_merely_unwrapped():
    # ``alert(1)`` must not leak out as visible text where the <script> tag was.
    html = render_markdown('<script>alert(1)</script>')
    assert 'alert(1)' not in html
    assert html.strip() == ''


def test_javascript_url_is_stripped_but_the_link_text_survives():
    html = render_markdown('[click](javascript:alert(1))')
    assert 'href' not in html
    assert 'click' in html


def test_safe_link_keeps_its_href_and_gains_rel():
    html = render_markdown('[site](https://example.com)')
    assert 'href="https://example.com"' in html
    assert 'rel="noopener noreferrer"' in html


def test_raw_html_is_passed_through_by_the_parser_then_removed_by_the_sanitizer():
    # The premise of the phase: without sanitizing, the <script> would survive.
    import markdown as _markdown

    raw = _markdown.markdown('<script>alert(1)</script>', output_format='html')
    assert '<script>' in raw
    assert '<script>' not in rendering.sanitize_html(raw)


# --- Determinism ------------------------------------------------------------


DETERMINISM_SOURCE = """# Heading

A paragraph with *em*, **strong**, `code`, and a [link](https://example.com).

- one
- two

| a | b |
| - | - |
| 1 | 2 |

```python
print("hi")
```
"""


def test_the_same_input_renders_identically_twice():
    first = render_markdown(DETERMINISM_SOURCE)
    second = render_markdown(DETERMINISM_SOURCE)
    assert first == second


def test_render_is_pure_and_repeatable_across_calls():
    assert rendering.render('hello *world*') == rendering.render('hello *world*')


# --- Basic conversion -------------------------------------------------------


def test_emphasis_and_code_are_converted():
    html = render_markdown('Some *em* and **strong** and `code`.')
    assert '<em>em</em>' in html
    assert '<strong>strong</strong>' in html
    assert '<code>code</code>' in html


def test_empty_and_none_render_to_the_empty_string():
    assert render_markdown('') == ''
    assert rendering.render(None) == ''


def test_non_string_input_is_coerced():
    assert '7' in rendering.render(7)


# --- Flavors ----------------------------------------------------------------


def test_gfm_renders_a_table():
    md = '| a | b |\n| - | - |\n| 1 | 2 |'
    html = rendering.render(md, MarkdownFlavor.GFM)
    assert '<table>' in html
    assert '<th>a</th>' in html
    assert '<td>1</td>' in html


def test_commonmark_leaves_a_table_as_text():
    md = '| a | b |\n| - | - |\n| 1 | 2 |'
    html = rendering.render(md, MarkdownFlavor.COMMONMARK)
    assert '<table>' not in html


def test_gfm_highlights_a_fenced_code_block():
    md = '```python\nprint("hi")\n```'
    html = rendering.render(md, MarkdownFlavor.GFM)
    # Pygments emits the configured css_class container and token spans; the
    # sanitizer must keep both the class and the spans.
    assert 'class="highlight"' in html
    assert '<span' in html


def test_commonmark_leaves_a_fence_as_a_plain_code_block():
    md = '```python\nprint("hi")\n```'
    html = rendering.render(md, MarkdownFlavor.COMMONMARK)
    assert 'class="highlight"' not in html
    assert '<code>' in html


def test_unknown_flavor_raises_from_the_pure_renderer():
    with pytest.raises(ValueError):
        rendering.render('x', 'not-a-flavor')
    with pytest.raises(ValueError):
        rendering.validate_flavor('not-a-flavor')


# --- Rendering bounds (the cheap-DoS guard) ---------------------------------
#
# Python-Markdown's inline-emphasis pass is quadratic in the emphasis-marker
# count, so an unbounded render of attacker-shaped Markdown pins a worker. These
# pin the bound that core.rendering.render enforces for every caller -- the entry
# save path and the Phase 15 preview endpoint included.


def test_a_body_over_the_length_bound_is_rejected():
    with pytest.raises(rendering.RenderInputTooLarge) as excinfo:
        rendering.render('a' * (rendering.MAX_RENDER_CHARS + 1))
    assert str(rendering.MAX_RENDER_CHARS) in str(excinfo.value)


def test_exactly_at_the_length_bound_is_allowed():
    # The bound is "exceeds", not "reaches": a body at the limit still renders.
    at_limit = 'a' * rendering.MAX_RENDER_CHARS
    assert rendering.render(at_limit) != ''


def test_a_body_with_too_many_emphasis_markers_is_rejected():
    markers = '*' * (rendering.MAX_EMPHASIS_MARKERS + 1)
    # Well under the length bound: the marker cap is what stops this one.
    assert len(markers) <= rendering.MAX_RENDER_CHARS
    with pytest.raises(rendering.RenderInputTooLarge) as excinfo:
        rendering.render(markers)
    assert 'emphasis' in str(excinfo.value)


def test_the_marker_bound_is_inclusive_of_the_limit():
    assert rendering.check_renderable('*' * rendering.MAX_EMPHASIS_MARKERS) is not None
    with pytest.raises(rendering.RenderInputTooLarge):
        rendering.check_renderable('*' * (rendering.MAX_EMPHASIS_MARKERS + 1))


def test_a_realistic_body_well_under_the_bounds_renders():
    body = ('word *em* ' * 200).strip()
    assert len(body) < rendering.MAX_RENDER_CHARS
    assert body.count('*') <= rendering.MAX_EMPHASIS_MARKERS
    assert '<em>em</em>' in rendering.render(body)


def test_the_read_path_enforces_the_same_bound():
    # The bound lives in core.rendering.render, so core.config.render_markdown
    # (what Entry.save calls) inherits it rather than each caller remembering.
    with pytest.raises(rendering.RenderInputTooLarge):
        render_markdown('*' * (rendering.MAX_EMPHASIS_MARKERS + 1))


def test_check_renderable_coerces_like_render():
    assert rendering.check_renderable(None) == ''
    assert rendering.check_renderable(7) == '7'
    assert rendering.check_renderable('ok') == 'ok'


# --- The read path resolves the Setting (proves P0) -------------------------


def test_default_flavor_is_read_when_no_row_is_present():
    Setting.objects.filter(key=MARKDOWN_FLAVOR_KEY).delete()
    assert markdown_flavor() == rendering.DEFAULT_FLAVOR.value


def test_changing_the_setting_changes_the_rendered_output():
    md = '| a | b |\n| - | - |\n| 1 | 2 |'

    set_flavor(MarkdownFlavor.GFM.value)
    assert '<table>' in render_markdown(md)

    set_flavor(MarkdownFlavor.COMMONMARK.value)
    assert '<table>' not in render_markdown(md)


def test_an_unknown_flavor_falls_back_to_the_default_and_is_audited(events):
    set_flavor('made-up')
    assert markdown_flavor() == rendering.DEFAULT_FLAVOR.value
    assert any(action == 'setting.read.invalid' for action, _ in events)
    # The render still succeeds rather than 500ing the page.
    assert render_markdown('# hi').startswith('<h1>')


def test_explicit_flavor_overrides_the_setting():
    set_flavor(MarkdownFlavor.COMMONMARK.value)
    md = '| a | b |\n| - | - |\n| 1 | 2 |'
    assert '<table>' in render_markdown(md, MarkdownFlavor.GFM)
