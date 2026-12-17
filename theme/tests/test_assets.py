"""Phase F2 gate tests: the design-system asset pipeline is wired and local.

Deterministic and offline. They assert on the rendered head (only same-origin
assets, in cascade order, with the font preload and the vendored Bootstrap
copy), on the vendored files against their committed lock, and on the authored
byte budgets. The half of the F2 acceptance bar that needs a rendering engine --
axe, the font actually loading, the token actually resolving -- is the browser
lane in ``test_browser.py``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

from django.conf import settings
from django.template.loader import render_to_string

BASE_DIR = Path(settings.BASE_DIR)
THEME_STATIC = BASE_DIR / 'theme' / 'static' / 'theme'
LOCK_PATH = BASE_DIR / 'theme' / 'assets.lock.json'
BUDGET_SCRIPT = BASE_DIR / 'bin' / 'check_theme_budgets.py'

# Every stylesheet base.html must link, in the order it must link them. The
# first is the Bootstrap layer wrapper: it establishes the whole layer order
# (`@layer bootstrap, tokens, base, components, utilities;`) and imports the
# vendored Bootstrap into the bottom layer, so it has to be parsed first. The
# rest follow the cascade they read: font faces, then token values, then element
# defaults, then components, then utilities.
CSS_LAYERS = (
    'theme/css/bootstrap.css',
    'theme/css/fonts.css',
    'theme/css/tokens.css',
    'theme/css/base.css',
    'theme/css/components.css',
    'theme/css/utilities.css',
)


class _AssetRefs(HTMLParser):
    """Collect every ``href``/``src`` attribute value in a document."""

    def __init__(self) -> None:
        super().__init__()
        self.refs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name in {'href', 'src'} and value:
                self.refs.append(value)


def _head() -> str:
    return render_to_string('theme/base.html')


def test_rendered_page_references_no_third_party_origin():
    """Every asset the base layout loads is same-origin (frontend.md §8.3).

    This is the deterministic form of "no request leaves the origin at first
    paint": a reference with a host in its netloc would be an off-origin fetch.
    """
    parser = _AssetRefs()
    parser.feed(_head())

    assert parser.refs, 'expected the base layout to reference some assets'
    off_origin = [ref for ref in parser.refs if urlparse(ref).netloc]
    assert off_origin == [], f'off-origin asset references: {off_origin}'


def test_static_asset_paths_are_root_relative_on_nested_pages():
    """Entry pages need root-relative assets so module URLs do not nest below the route."""
    assert settings.STATIC_URL == '/static/'
    parser = _AssetRefs()
    parser.feed(_head())
    assets = [ref for ref in parser.refs if 'theme/' in ref]
    assert assets
    assert all(ref.startswith('/static/') for ref in assets)


def test_head_links_the_css_layers_in_cascade_order():
    head = _head()
    positions = [head.index(path) for path in CSS_LAYERS]
    assert positions == sorted(positions), 'CSS layers are linked out of order'


def test_head_preloads_the_body_font():
    head = _head()
    assert 'rel="preload"' in head
    assert 'as="font"' in head
    assert 'theme/fonts/inter/inter-latin-400-normal.woff2' in head


def test_bootstrap_is_served_from_our_own_origin():
    """Bootstrap reaches the page from our origin through the layer wrapper.

    The <head> links ``theme/css/bootstrap.css`` (not the vendored file
    directly); that wrapper ``@import``s the vendored copy. Both live under our
    own origin, so no request leaves for the CDN (frontend.md Decision D2).
    """
    head = _head()
    assert '/static/theme/css/bootstrap.css' in head
    assert 'cdn.jsdelivr.net' not in head

    wrapper = (THEME_STATIC / 'css' / 'bootstrap.css').read_text(encoding='utf-8')
    assert 'vendor/bootstrap/bootstrap.min.css' in wrapper


def test_htmx_is_pinned_and_loaded_locally_before_authored_modules():
    head = _head()
    assert '/static/theme/vendor/htmx/htmx.min.js' in head
    assert head.index('theme/vendor/htmx/htmx.min.js') < head.index('theme/js/main.js')
    assert '<meta name="csrf-token"' in head


def test_bootstrap_is_the_lowest_cascade_layer():
    """Maarifa's layers are pinned above Bootstrap's (frontend.md §5.1).

    An unlayered rule is compared to a layered one before specificity, so
    Bootstrap left unlayered beats every element rule Maarifa writes in
    ``@layer base`` -- verified in a real browser. The wrapper is the single
    place that prevents it, by declaring `bootstrap` first in one `@layer`
    statement and importing the vendored file into that layer. Pin both.
    """
    wrapper = (THEME_STATIC / 'css' / 'bootstrap.css').read_text(encoding='utf-8')
    assert '@layer bootstrap, tokens, base, components, utilities;' in wrapper
    assert 'layer(bootstrap)' in wrapper


def test_authored_assets_are_within_the_byte_budgets():
    """The budget script is the gate; run the real entry point, not a copy."""
    result = subprocess.run(
        [sys.executable, str(BUDGET_SCRIPT)],
        capture_output=True,
        text=True,
        cwd=BASE_DIR,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_vendored_assets_match_the_committed_lock():
    """On-disk bytes equal the pinned size and sha256 in theme/assets.lock.json.

    Offline: it re-hashes the vendored files rather than re-fetching them, so it
    stays a fast gate test. Whether upstream still serves the same bytes is what
    `bin/build_theme_assets.py --check` verifies, and that needs the network.
    """
    lock = json.loads(LOCK_PATH.read_text(encoding='utf-8'))
    assert lock['files'], 'the lock file records no assets'

    for entry in lock['files']:
        data = (THEME_STATIC / entry['path']).read_bytes()
        assert len(data) == entry['bytes'], f"{entry['path']}: byte size drifted"
        assert hashlib.sha256(data).hexdigest() == entry['sha256'], (
            f"{entry['path']}: content drifted from the lock"
        )


def test_asset_builder_and_lock_pin_the_same_htmx_release():
    lock = json.loads(LOCK_PATH.read_text(encoding='utf-8'))
    spec = importlib.util.spec_from_file_location(
        'build_theme_assets', BASE_DIR / 'bin' / 'build_theme_assets.py'
    )
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    htmx = next(entry for entry in lock['files'] if entry['path'].endswith('htmx.min.js'))

    assert builder.HTMX_VERSION == lock['htmx']
    assert builder.HTMX_URL == htmx['url']


def test_sprite_contains_every_pinned_icon():
    lock = json.loads(LOCK_PATH.read_text(encoding='utf-8'))
    sprite_entry = next(
        entry for entry in lock['files']
        if entry['path'].endswith('lucide-sprite.svg')
    )
    sprite = (THEME_STATIC / 'icons' / 'lucide-sprite.svg').read_text(encoding='utf-8')

    for name in sprite_entry['icons']:
        assert f'id="mf-icon-{name}"' in sprite, f'sprite is missing "{name}"'


def test_test_page_renders_the_three_acceptance_elements(test_page_templates):
    """The fixture page renders, with an Inter heading, a Lucide icon, and a
    token-coloured button (the F2 acceptance bar, minus the browser half)."""
    html = render_to_string('theme/test_page.html')

    assert 'font-family: "Inter"' in html
    assert 'mf-icon-check' in html
    assert 'var(--color-primary-dark)' in html
