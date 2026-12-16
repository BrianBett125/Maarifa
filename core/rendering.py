"""Markdown rendering and HTML sanitization (plan §1.4, Phase 13).

Entries are authored as Markdown and displayed as HTML. This module is the one
place that turns Markdown into HTML safely:

* :func:`render` parses Markdown to HTML with a named *flavor* (a fixed set of
  Markdown extensions) and then sanitizes the result.
* :func:`sanitize_html` is the sanitizer on its own, so a caller that already has
  HTML (the Phase 15 preview) can clean it without re-parsing.
* :class:`MarkdownFlavor` names the extension sets the ``editor.markdown_flavor``
  ``Setting`` selects between.
* :func:`check_renderable` bounds the work a render can cost -- length and
  emphasis-marker count -- and :func:`render` calls it, so no caller can hand the
  parser an input that pins a worker (see "Rendering bounds" below).

Why a sanitizer is not optional: Python-Markdown passes raw HTML through
verbatim -- ``<script>`` in the source reaches the output unchanged -- so
"render Markdown" on user input without sanitizing is a stored-XSS hole.
:mod:`nh3` (Rust ``ammonia``) strips everything outside a fixed allowlist, drops
``javascript:``/``data:`` URLs, and removes the content of ``<script>``/``<style>``.

The module is deterministic and free of ORM access -- the same ``(text, flavor)``
always yields the same HTML -- so the storage write path
(``core.models.Entry.save``), the data migration that backfills ``body_html``,
and the gate tests all share one renderer, and the Phase 14 migration can call it
without importing a model. The read-path entry point that resolves the
configured flavor is ``core.config.render_markdown``.
"""

import markdown as _markdown
import nh3
from django.db import models

# ---------------------------------------------------------------------------
# Flavors
# ---------------------------------------------------------------------------


class MarkdownFlavor(models.TextChoices):
    """The Markdown extension set a caller renders with (plan §1.4, Phase 13).

    A *flavor* is which extras the parser turns on, not a different parser.
    ``commonmark`` is the baseline -- core Markdown only, so an operator who
    wants the most predictable output selects it. ``gfm`` adds the GitHub-ish
    set: tables, fenced code, definition lists, footnotes, and server-side syntax
    highlighting of fenced code through Pygments.

    The flavor is a fixed enumeration rather than a free-form extension list
    because a caller that could name arbitrary extensions could reach into
    Python-Markdown's config. Adding a flavor is a code change; selecting one is
    a Setting edit.
    """

    COMMONMARK = 'commonmark', 'CommonMark (baseline)'
    GFM = 'gfm', 'GitHub-flavored'


DEFAULT_FLAVOR = MarkdownFlavor.GFM

# The extensions each flavor enables. ``extra`` bundles abbr, attr_list,
# def_list, fenced_code, footnotes, and tables; ``codehilite`` must follow
# ``extra`` (which brings ``fenced_code``) so fenced blocks are highlighted
# rather than emitted as a plain ``<pre><code>``.
_FLAVOR_EXTENSIONS = {
    MarkdownFlavor.COMMONMARK: [],
    MarkdownFlavor.GFM: ['extra', 'sane_lists', 'nl2br', 'codehilite'],
}

# ``guess_lang=False``: guessing a language for an unlabelled fence is slow and
# usually wrong; an unlabelled block stays plain code. ``css_class='highlight'``
# is the class Phase 15's Pygments stylesheet targets.
_EXTENSION_CONFIGS = {
    'codehilite': {
        'css_class': 'highlight',
        'guess_lang': False,
        'linenums': False,
        'use_pygments': True,
    },
}


# ---------------------------------------------------------------------------
# Sanitizer allowlist
# ---------------------------------------------------------------------------

# Every tag the renderer can emit, plus the common text-formatting tags a
# Markdown source may legitimately produce. Images are deliberately absent: a
# Markdown ``![]()`` link is attachment territory (Phase 16), and an ``<img>``
# from arbitrary Markdown is a tracking-pixel and mixed-content vector.
_ALLOWED_TAGS = {
    'a', 'abbr', 'b', 'blockquote', 'br', 'cite', 'code', 'dd', 'del', 'dfn',
    'div', 'dl', 'dt', 'em', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'i',
    'ins', 'kbd', 'li', 'mark', 'ol', 'p', 'pre', 'q', 's', 'samp', 'small',
    'span', 'strong', 'sub', 'sup', 'table', 'tbody', 'td', 'tfoot', 'th',
    'thead', 'tr', 'u', 'ul', 'var',
}

# ``class`` is allowed only on the tags the renderer and Pygments emit, so a
# code block keeps its ``highlight``/token classes. ``id`` and ``name`` are
# never allowed (DOM-clobbering vectors); ``attr_list`` source that sets one has
# it stripped.
_ALLOWED_ATTRIBUTES = {
    'a': {'href', 'title', 'class'},
    'code': {'class'},
    'div': {'class'},
    'pre': {'class'},
    'span': {'class', 'title'},
    'table': {'class'},
    'td': {'align', 'colspan', 'rowspan'},
    'th': {'align', 'colspan', 'rowspan'},
    'thead': {'class'},
    'tbody': {'class'},
    'tr': {'class'},
    'ul': {'class'},
    'ol': {'class'},
}

# Content-bearing tags whose entire subtree is dropped, not merely unwrapped: a
# ``<script>alert(1)</script>`` must not leave ``alert(1)`` visible as text.
_ALLOWED_CONTENT_TAGS = {'script', 'style'}

# Only these URL schemes survive on a link. ``javascript:`` and ``data:`` are
# stripped, which is what makes a ``[x](javascript:alert(1))`` link inert.
_ALLOWED_URL_SCHEMES = {'http', 'https', 'mailto'}


def validate_flavor(flavor):
    """Return ``flavor`` as a known :class:`MarkdownFlavor` value, or raise.

    The one definition of a valid flavor, shared by the read path (which falls
    back to the default on an unknown value) and a caller that wants to reject
    a bad one outright.
    """
    try:
        return MarkdownFlavor(flavor).value
    except ValueError as exc:
        valid = ', '.join(MarkdownFlavor.values)
        raise ValueError(
            f'unknown markdown flavor {flavor!r}; expected one of {valid}'
        ) from exc


# ---------------------------------------------------------------------------
# Rendering bounds
# ---------------------------------------------------------------------------

# Rendering is not free: Python-Markdown's inline-emphasis pass is quadratic in
# the number of emphasis markers, so a body dense with ``*``/``_`` costs seconds
# to minutes of CPU. A preview endpoint or a form that renders whatever it is
# handed is therefore a cheap denial-of-service -- 150 KB of ``*a*`` took ~90 s
# to render in the venv this was measured in. The bounds below make the work a
# function of the input's *shape*, not just its size:
#
# * ``MAX_RENDER_CHARS`` caps the linear work (parsing, sanitizing, memory).
# * ``MAX_EMPHASIS_MARKERS`` caps the quadratic work; 8000 markers is far beyond
#   any real prose (a very heavily formatted 200 KB document uses a few hundred)
#   and keeps the worst case under a second.
#
# Both are enforced by :func:`check_renderable`, which :func:`render` calls, so
# every caller -- the entry save path, the backfill migration, and the Phase 15
# preview endpoint -- is bounded by the same rule and none of them has to
# remember it.
MAX_RENDER_CHARS = 200_000
MAX_EMPHASIS_MARKERS = 8000


class RenderInputTooLarge(ValueError):
    """Input exceeds a rendering bound (:data:`MAX_RENDER_CHARS` or marker count).

    A ``ValueError`` subclass so a caller that already catches ``ValueError``
    (or ``MarkdownFlavor``'s own) still sees it, while a caller that wants to
    tell "too big to render" apart from a bad flavor can.
    """


def check_renderable(text):
    """Raise :class:`RenderInputTooLarge` if ``text`` is too large or too dense.

    The one gate for the rendering bounds. Returns the text (coerced with
    ``str``, ``None`` becoming ``'') so a caller can chain it. See the module
    comment above :data:`MAX_RENDER_CHARS` for why an emphasis-marker count is a
    bound and a byte count alone is not.
    """
    text = '' if text is None else str(text)
    if len(text) > MAX_RENDER_CHARS:
        raise RenderInputTooLarge(
            f'body is {len(text)} characters; the maximum renderable length is '
            f'{MAX_RENDER_CHARS}'
        )
    markers = text.count('*') + text.count('_')
    if markers > MAX_EMPHASIS_MARKERS:
        raise RenderInputTooLarge(
            f'body has {markers} emphasis markers; the maximum is '
            f'{MAX_EMPHASIS_MARKERS}'
        )
    return text


def sanitize_html(html):
    """Return ``html`` with everything outside the allowlist removed.

    The single sanitizer: :func:`render` calls it, and a caller that already
    holds HTML (the Phase 15 preview) calls it directly. Deterministic -- the
    same input always yields the same output -- so a cached render and a fresh
    one agree.
    """
    if not html:
        return ''
    return nh3.clean(
        html,
        tags=_ALLOWED_TAGS,
        clean_content_tags=_ALLOWED_CONTENT_TAGS,
        attributes=_ALLOWED_ATTRIBUTES,
        url_schemes=_ALLOWED_URL_SCHEMES,
        link_rel='noopener noreferrer',
        url_relative='pass_through',
    )


def render(text, flavor=DEFAULT_FLAVOR, *, link_resolver=None):
    """Render Markdown ``text`` to sanitized HTML.

    The one entry point for turning a Markdown body into display HTML. ``text``
    is parsed with ``flavor``'s extensions and the result is passed through
    :func:`sanitize_html`, so raw HTML in the source cannot survive as
    executable markup. A non-string ``text`` is coerced with ``str``; ``None``
    and the empty string render to ``''``.

    The input is bounded by :func:`check_renderable` before it is parsed, so the
    cost of a render is a function of the input's shape as well as its size.
    Without that gate this function -- reached from ``Entry.save`` and the Phase
    15 preview endpoint -- is a cheap denial-of-service: Python-Markdown's
    inline-emphasis pass is quadratic in the emphasis-marker count, so 150 KB of
    ``*a*`` costs roughly a minute and a half of CPU. Every caller inherits the
    bound because it lives here, not at each call site.

    Raises :class:`RenderInputTooLarge` when the input exceeds the bound, and
    ``ValueError`` for an unknown ``flavor``: a caller that names a flavor
    explicitly gets a loud failure rather than a silent fall back, so a
    misconfigured write is caught. (The read path,
    ``core.config.render_markdown``, is the one that degrades gracefully on a bad
    flavor name; it does not swallow :class:`RenderInputTooLarge`.)
    """
    if text is None:
        return ''
    text = check_renderable(text)
    extensions = _FLAVOR_EXTENSIONS[validate_flavor(flavor)]
    extensions = list(extensions)
    if link_resolver is not None:
        from .wiki_links import WikiLinkExtension

        extensions.append(WikiLinkExtension(link_resolver))
    html = _markdown.markdown(
        str(text),
        extensions=extensions,
        extension_configs=_EXTENSION_CONFIGS,
        output_format='html',
    )
    return sanitize_html(html)


__all__ = [
    'DEFAULT_FLAVOR',
    'MAX_EMPHASIS_MARKERS',
    'MAX_RENDER_CHARS',
    'MarkdownFlavor',
    'RenderInputTooLarge',
    'check_renderable',
    'render',
    'sanitize_html',
    'validate_flavor',
]
