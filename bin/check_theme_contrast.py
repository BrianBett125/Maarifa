#!/usr/bin/env python
"""Assert the design system's colour contrast (frontend.md §5.2, §9.2).

Deterministic: the token values are literals in ``tokens.css`` and WCAG contrast
is a fixed formula, so this belongs in a script, not in a model's judgement, and
not in a browser. It reads the two token blocks (light ``:root`` and dark
``[data-theme="dark"]``), resolves the ``var()`` chains (the lifecycle
``--state-*`` names alias the semantic colours), and checks every text and
UI-boundary pair the components actually form against the WCAG 2.2 AA bar:

* body text and links: 4.5:1
* large text, and non-text UI boundaries (control borders, the focus ring): 3:1

Both themes are checked, so a value that drops below the bar in either one fails
the build rather than shipping. frontend.md §5.2 says any failing pair is
darkened until it passes; the values in ``tokens.css`` are the ones that already
cleared the bar.

Run::

    python bin/check_theme_contrast.py

Exit code 0 when every pair passes, 1 when any does not, so CI and the pytest
lane fail on a regression.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

TOKENS_CSS = (
    Path(__file__).resolve().parent.parent
    / 'theme'
    / 'static'
    / 'theme'
    / 'css'
    / 'tokens.css'
)

# (foreground token, background token, minimum ratio, what the pair is for).
# Every pair below is one the components actually render; a new component that
# paints a token on another adds its pair here, so the gate stays the single
# statement of what "passes" means.
TEXT_PAIRS = (
    ('--color-ink', '--color-surface', 'body ink on a card/panel'),
    ('--color-ink', '--color-surface-alt', 'body ink on the app background'),
    ('--color-ink', '--color-canvas', 'body ink on the page canvas'),
    ('--color-charcoal', '--color-surface', 'metadata on a card/panel'),
    ('--color-charcoal', '--color-surface-alt', 'metadata on the app background'),
    ('--color-charcoal', '--color-canvas', 'metadata on the page canvas'),
    ('--color-primary-light', '--color-surface', 'wordmark and link text'),
    ('--color-primary-light', '--color-surface-alt', 'active navigation text'),
    ('--color-surface-inverse', '--color-primary', 'white text on the primary fill'),
    ('--color-primary-dark', '--color-surface-inverse', 'green text on an inverse button'),
    ('--color-surface-inverse', '--color-primary-dark', 'white text on a dark green button'),
    ('--color-accent-ink', '--color-accent', 'accent button text'),
    ('--color-accent-ink', '--color-accent-hover', 'accent button text on hover'),
    ('--color-success-ink', '--color-success-surface', 'success text on its tint'),
    ('--color-warning-ink', '--color-warning-surface', 'warning text on its tint'),
    ('--color-danger', '--color-danger-surface', 'error text on its tint'),
    ('--state-draft', '--color-surface-alt', 'Draft badge ink on its tint'),
    ('--color-ink', '--color-info-surface', 'In progress status on its tint'),
    ('--state-reviewing', '--color-warning-surface', 'Reviewing status on its tint'),
    ('--state-mastered', '--color-success-surface', 'Mastered status on its tint'),
)

UI_PAIRS = (
    ('--color-charcoal', '--color-surface-alt', 'a control border on the background'),
    ('--color-charcoal', '--color-canvas', 'a control border on the page canvas'),
    ('--color-charcoal', '--color-surface', 'a control border on a card'),
    ('--color-primary-light', '--color-surface', 'the focus ring on a card'),
)

TEXT_MIN = 4.5
UI_MIN = 3.0

_SELECTOR_LIGHT = ':root'
_SELECTOR_DARK = '[data-theme="dark"]'

_DECL = re.compile(r'(--[a-z0-9-]+)\s*:\s*([^;]+);')
_VAR = re.compile(r'var\((--[a-z0-9-]+)\)')
_HEX = re.compile(r'#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})\b')


def _selector_block(text: str, selector: str) -> str:
    """Return the body of the first ``selector { ... }``, braces balanced.

    A regex is not enough: the value blocks contain nested ``{``/``}`` is false
    here, but the ``@layer`` wrappers do, so the body is found by matching braces
    from the selector's opening brace. Returns ``''`` when the selector is absent.
    """
    index = text.find(selector)
    if index == -1:
        return ''
    open_brace = text.find('{', index + len(selector))
    if open_brace == -1:
        return ''
    depth = 0
    for position in range(open_brace, len(text)):
        char = text[position]
        if char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0:
                return text[open_brace + 1 : position]
    raise ValueError(f'unbalanced braces after {selector!r}')


def _declarations(block: str) -> dict[str, str]:
    return {name: value.strip() for name, value in _DECL.findall(block)}


def _resolve(name: str, table: dict[str, str], fallback: dict[str, str]) -> str:
    """Follow ``var(--x)`` aliases to a literal, across themes.

    The dark block re-declares every theme-specific color and state token. Values
    shared by both themes fall back to the light table.
    """
    value = table.get(name)
    if value is None:
        value = fallback.get(name)
    if value is None:
        raise KeyError(f'token {name!r} is not defined')
    alias = _VAR.fullmatch(value)
    if alias:
        return _resolve(alias.group(1), table, fallback)
    return value


def _channel(value: int) -> float:
    normal = value / 255
    return normal / 12.92 if normal <= 0.04045 else ((normal + 0.055) / 1.055) ** 2.4


def _luminance(colour: str) -> float:
    match = _HEX.search(colour)
    if match is None:
        raise ValueError(f'not an opaque hex colour: {colour!r}')
    digits = match.group(1)
    if len(digits) == 3:
        digits = ''.join(ch * 2 for ch in digits)
    red, green, blue = (int(digits[i : i + 2], 16) for i in (0, 2, 4))
    return (
        0.2126 * _channel(red) + 0.7152 * _channel(green) + 0.0722 * _channel(blue)
    )


def contrast_ratio(foreground: str, background: str) -> float:
    """WCAG 2.2 contrast ratio between two opaque colours."""
    first, second = _luminance(foreground), _luminance(background)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def _check(
    pairs: tuple[tuple[str, str, str], ...],
    table: dict[str, str],
    fallback: dict[str, str],
    minimum: float,
) -> list[tuple[str, str, str, float, float, bool]]:
    rows = []
    for foreground, background, purpose in pairs:
        fg = _resolve(foreground, table, fallback)
        bg = _resolve(background, table, fallback)
        ratio = contrast_ratio(fg, bg)
        rows.append((foreground, background, purpose, ratio, minimum, ratio >= minimum))
    return rows


def measure() -> dict[str, list[tuple[str, str, str, float, float, bool]]]:
    """Every checked pair for both themes, with its ratio and verdict."""
    text = TOKENS_CSS.read_text(encoding='utf-8')
    light = _declarations(_selector_block(text, _SELECTOR_LIGHT))
    dark = _declarations(_selector_block(text, _SELECTOR_DARK))
    if not light:
        raise ValueError(f'{TOKENS_CSS} has no {_SELECTOR_LIGHT} block')
    if not dark:
        raise ValueError(f'{TOKENS_CSS} has no {_SELECTOR_DARK} block')
    return {
        'light': _check(TEXT_PAIRS, light, light, TEXT_MIN)
        + _check(UI_PAIRS, light, light, UI_MIN),
        'dark': _check(TEXT_PAIRS, dark, light, TEXT_MIN)
        + _check(UI_PAIRS, dark, light, UI_MIN),
    }


def main() -> int:
    results = measure()
    failures = 0
    for theme in ('light', 'dark'):
        print(f'{theme.upper()}')
        for foreground, background, purpose, ratio, minimum, ok in results[theme]:
            state = 'ok' if ok else 'FAIL'
            if not ok:
                failures += 1
            print(
                f'  {ratio:5.2f}:1  (min {minimum:>3})  {state:<4}  '
                f'{foreground} on {background}  -- {purpose}'
            )
        print()
    if failures:
        print(f'{failures} pair(s) below the WCAG 2.2 AA bar')
        return 1
    print(f'all {len(results["light"]) * 2} pairs pass in both themes')
    return 0


if __name__ == '__main__':
    sys.exit(main())
