#!/usr/bin/env python
"""Enforce the frontend asset byte budgets (frontend.md §8.3).

Deterministic: the budgets are constants and the inputs are files on disk, so
this belongs in a script, not in a model's judgement. Authored CSS is every
stylesheet we write: the Bootstrap layer wrapper, the @font-face rules in
fonts.css, and the four design-system layers (tokens, base, components,
utilities). Authored JS is everything under ``theme/static/theme/js/``. Vendored
third-party files are excluded: Bootstrap itself is pinned and hashed in
``theme/assets.lock.json``, not authored here.

Run::

    python bin/check_theme_budgets.py

Exit code 0 while both budgets hold, 1 when either is exceeded, so CI and the
pytest lane fail on a regression.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
THEME_STATIC = REPO_ROOT / 'theme' / 'static' / 'theme'

# Every stylesheet the §8.3 CSS budget counts, in load order: the Bootstrap
# layer wrapper (which fixes the cascade order and imports the vendored file
# into its bottom layer), the @font-face rules in fonts.css, then the four
# Maarifa cascade layers (tokens, base, components, utilities).
AUTHORED_CSS = (
    'bootstrap.css',
    'fonts.css',
    'tokens.css',
    'base.css',
    'components.css',
    'utilities.css',
)

# The CSS budget was 30 KB while the authored stylesheets only carried tokens,
# the base elements, and the app shell (Phases F1-F5). Phase F6-F9 grew them to
# the whole learner surface (hero, toolbar, tables, cards, forms, editor,
# lifecycle controls), which the original figure was never sized for. The budget
# is a regression guard, not a target: it is re-derived from the shipped size
# with headroom, not used to trim the design to fit. See frontend.md §8.3.
CSS_BUDGET_BYTES = 48 * 1024
JS_BUDGET_BYTES = 20 * 1024


def authored_css_bytes() -> int:
    """Total bytes of every stylesheet we author.

    A missing stylesheet is an error, not a zero: the load order is a contract,
    so silently dropping one to "pass" the budget would hide a real break.
    """
    return sum(
        (THEME_STATIC / 'css' / name).stat().st_size for name in AUTHORED_CSS
    )


def authored_js_bytes() -> int:
    """Total bytes of the JavaScript islands (there are none until Phase F4)."""
    js_dir = THEME_STATIC / 'js'
    if not js_dir.is_dir():
        return 0
    return sum(path.stat().st_size for path in sorted(js_dir.rglob('*.js')))


def measure() -> dict[str, int | bool]:
    """Return each measured byte count, its budget, and whether it holds."""
    css_bytes = authored_css_bytes()
    js_bytes = authored_js_bytes()
    return {
        'css_bytes': css_bytes,
        'css_budget': CSS_BUDGET_BYTES,
        'css_ok': css_bytes <= CSS_BUDGET_BYTES,
        'js_bytes': js_bytes,
        'js_budget': JS_BUDGET_BYTES,
        'js_ok': js_bytes <= JS_BUDGET_BYTES,
    }


def main() -> int:
    result = measure()
    css_state = 'ok' if result['css_ok'] else 'OVER BUDGET'
    js_state = 'ok' if result['js_ok'] else 'OVER BUDGET'
    print(
        f"CSS  {result['css_bytes']:>7,} / {result['css_budget']:>7,} bytes  "
        f"{css_state}"
    )
    print(
        f"JS   {result['js_bytes']:>7,} / {result['js_budget']:>7,} bytes  "
        f"{js_state}"
    )
    return 0 if (result['css_ok'] and result['js_ok']) else 1


if __name__ == '__main__':
    sys.exit(main())
