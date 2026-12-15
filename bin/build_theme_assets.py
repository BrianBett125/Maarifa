#!/usr/bin/env python
"""Fetch and pin the theme's third-party assets (frontend.md Phase F2).

Deterministic and idempotent: every version is pinned below, every download is
hashed, and the whole thing is re-runnable. It writes the vendored Bootstrap
files, the self-hosted Inter woff2 subsets, and the assembled Lucide icon
sprite, plus ``theme/assets.lock.json`` recording each asset's source URL,
version, byte size, and sha256 so the provenance is auditable and a rerun can
detect drift.

Why a script instead of committing files by hand: the assets have exact
versions and the sprite is a mechanical transform of 16 upstream SVGs. That is
deterministic work, so it lives in a script (CLAUDE.md, "The two machine
spaces"), and the lock file makes the result verifiable rather than trusted.

Run::

    python bin/build_theme_assets.py
    python bin/build_theme_assets.py --check   # fail if a pinned asset drifted
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

# Pinned versions. Bootstrap matches the version django-bootstrap5 26.4 points
# at by default (checked in django_bootstrap5/core.py), so the vendored copy is
# a drop-in replacement for the CDN tag.
BOOTSTRAP_VERSION = '5.3.8'
INTER_FONTSOURCE_VERSION = '5.3.1'
LUCIDE_STATIC_VERSION = '1.88.0'
HTMX_VERSION = '2.0.11'

# Weights the type scale uses (frontend.md §5.3): regular, medium, semibold, bold.
INTER_WEIGHTS = (400, 500, 600, 700)

# The first slice of the Lucide set: exactly the icons the screens in §6 need,
# so the sprite stays small (frontend.md §8.3, "only-used icons").
LUCIDE_ICONS = (
    'menu',
    'x',
    'check',
    'chevron-down',
    'chevron-right',
    'plus',
    'pencil',
    'trash-2',
    'log-out',
    'user',
    'book-open',
    'file-text',
    'search',
    'triangle-alert',
    'clock',
    'paperclip',
)

REPO_ROOT = Path(__file__).resolve().parent.parent
THEME_STATIC = REPO_ROOT / 'theme' / 'static' / 'theme'
LOCK_PATH = REPO_ROOT / 'theme' / 'assets.lock.json'

BOOTSTRAP_BASE = f'https://cdn.jsdelivr.net/npm/bootstrap@{BOOTSTRAP_VERSION}/dist'
INTER_BASE = (
    f'https://cdn.jsdelivr.net/npm/@fontsource/inter@{INTER_FONTSOURCE_VERSION}/files'
)
LUCIDE_BASE = f'https://unpkg.com/lucide-static@{LUCIDE_STATIC_VERSION}/icons'
HTMX_URL = f'https://cdn.jsdelivr.net/npm/htmx.org@{HTMX_VERSION}/dist/htmx.min.js'

USER_AGENT = 'maarifa-build-theme-assets/1.0'


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
        if response.status != 200:
            raise SystemExit(f'fetch failed ({response.status}): {url}')
        return response.read()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_if_changed(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def build_sprite() -> tuple[bytes, list[dict]]:
    """Download each Lucide icon and stitch one ``<symbol>`` per icon."""
    symbols = []
    provenance = []
    for name in LUCIDE_ICONS:
        url = f'{LUCIDE_BASE}/{name}.svg'
        svg = fetch(url).decode('utf-8')
        match = re.search(r'<svg\b[^>]*>(.*)</svg>', svg, re.DOTALL)
        if not match:
            raise SystemExit(f'could not parse the SVG for icon "{name}"')
        inner = match.group(1).strip()
        # Lucide's root carries the stroke contract; lift it onto the <symbol>
        # so a <use> inherits it (and currentColor tracks the referencing text).
        symbols.append(
            '  <symbol id="mf-icon-%s" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            'stroke-linejoin="round">\n    %s\n  </symbol>' % (name, inner)
        )
        provenance.append(
            {'icon': name, 'url': url, 'bytes': len(svg), 'sha256': sha256(svg.encode())}
        )
    sprite = (
        '<svg xmlns="http://www.w3.org/2000/svg" style="display:none" '
        'aria-hidden="true">\n' + '\n'.join(symbols) + '\n</svg>\n'
    )
    return sprite.encode('utf-8'), provenance


def collect() -> tuple[dict[str, bytes], dict]:
    """Return every asset's bytes and the lock payload describing them."""
    assets: dict[str, bytes] = {}
    lock: dict = {
        'bootstrap': BOOTSTRAP_VERSION,
        'inter': INTER_FONTSOURCE_VERSION,
        'lucide_static': LUCIDE_STATIC_VERSION,
        'htmx': HTMX_VERSION,
        'files': [],
    }

    rel = 'vendor/htmx/htmx.min.js'
    data = fetch(HTMX_URL)
    assets[rel] = data
    lock['files'].append({'path': rel, 'url': HTMX_URL, 'bytes': len(data),
                          'sha256': sha256(data)})

    bootstrap_files = {
        'vendor/bootstrap/bootstrap.min.css': (
            f'{BOOTSTRAP_BASE}/css/bootstrap.min.css'
        ),
        'vendor/bootstrap/bootstrap.bundle.min.js': (
            f'{BOOTSTRAP_BASE}/js/bootstrap.bundle.min.js'
        ),
    }
    for rel, url in bootstrap_files.items():
        data = fetch(url)
        assets[rel] = data
        lock['files'].append({'path': rel, 'url': url, 'bytes': len(data),
                              'sha256': sha256(data)})

    for weight in INTER_WEIGHTS:
        rel = f'fonts/inter/inter-latin-{weight}-normal.woff2'
        url = f'{INTER_BASE}/inter-latin-{weight}-normal.woff2'
        data = fetch(url)
        assets[rel] = data
        lock['files'].append({'path': rel, 'url': url, 'bytes': len(data),
                              'sha256': sha256(data)})

    sprite, icons = build_sprite()
    rel = 'icons/lucide-sprite.svg'
    assets[rel] = sprite
    lock['files'].append({'path': rel, 'url': f'{LUCIDE_BASE}/{{name}}.svg',
                          'icons': list(LUCIDE_ICONS), 'bytes': len(sprite),
                          'sha256': sha256(sprite)})
    lock['icon_sources'] = icons

    return assets, lock


def load_lock() -> dict | None:
    if LOCK_PATH.exists():
        return json.loads(LOCK_PATH.read_text(encoding='utf-8'))
    return None


def check_drift(assets: dict[str, bytes], lock: dict) -> list[str]:
    """Verify the vendored assets against the committed lock.

    Two independent things must hold: the bytes upstream serves at the pinned
    versions still hash to the lock (detects upstream republishing), and the
    files on disk still hash to it (detects a local edit or a half-applied
    build). Reporting both keeps ``--check`` honest about what it covers.
    """
    problems = []
    previous = load_lock()
    if previous is None:
        return ['theme/assets.lock.json is missing; run without --check first']
    old = {entry['path']: entry['sha256'] for entry in previous['files']}
    for rel, data in assets.items():
        if old.get(rel) != sha256(data):
            problems.append(f'{rel}: sha256 differs from the lock file')
    for entry in previous['files']:
        path = THEME_STATIC / entry['path']
        if not path.is_file():
            problems.append(f"{entry['path']}: vendored file is missing on disk")
        elif sha256(path.read_bytes()) != entry['sha256']:
            problems.append(f"{entry['path']}: on-disk bytes differ from the lock")
    if previous.get('bootstrap') != lock['bootstrap']:
        problems.append('Bootstrap version changed')
    if previous.get('inter') != lock['inter']:
        problems.append('Inter version changed')
    if previous.get('lucide_static') != lock['lucide_static']:
        problems.append('Lucide version changed')
    if previous.get('htmx') != lock['htmx']:
        problems.append('HTMX version changed')
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--check',
        action='store_true',
        help=(
            'fetch upstream and compare against the lock file, and verify the '
            'vendored files on disk; write nothing, fail on any drift'
        ),
    )
    args = parser.parse_args(argv)

    assets, lock = collect()

    if args.check:
        problems = check_drift(assets, lock)
        for problem in problems:
            print(f'DRIFT: {problem}')
        if problems:
            return 1
        print(f'OK: {len(assets)} assets match theme/assets.lock.json')
        return 0

    for rel, data in assets.items():
        write_if_changed(THEME_STATIC / rel, data)
        print(f'wrote {rel} ({len(data):,} bytes)')
    LOCK_PATH.write_text(json.dumps(lock, indent=2) + '\n', encoding='utf-8')
    print(f'wrote {LOCK_PATH.relative_to(REPO_ROOT)} ({len(lock["files"])} entries)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
