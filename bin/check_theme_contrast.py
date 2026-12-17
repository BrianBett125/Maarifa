#!/usr/bin/env python
"""Assert the design system's colour contrast (frontend.md §5.2, §9.2).

Deterministic: the token values are literals in ``tokens.css`` and WCAG contrast
is a fixed formula, so this belongs in a script, not in a model's judgement, and
not in a browser. It reads the two token blocks (light ``:root`` and dark
``[data-theme="dark"]``), resolves the ``var()`` chains (the lifecycle
``--mf-state-*`` names alias the semantic colours), and checks every text and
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
    ('--mf-color-text', '--mf-color-bg', 'body ink on the app background'),
    ('--mf-color-text', '--mf-color-surface', 'body ink on a card/panel'),
    ('--mf-color-text', '--mf-color-surface-sunken', 'body ink on a sunken block'),
    ('--mf-color-text-muted', '--mf-color-bg', 'metadata on the app background'),
    ('--mf-color-text-muted', '--mf-color-surface', 'metadata on a card/panel'),
    ('--mf-color-accent', '--mf-color-bg', 'a link on the app background'),
    ('--mf-color-accent', '--mf-color-surface', 'a link on a card/panel'),
    ('--mf-color-accent-hover', '--mf-color-bg', 'a hovered link on the background'),
    ('--mf-color-brand-ink', '--mf-color-bg', 'brand text on the app background'),
    ('--mf-color-brand-ink', '--mf-color-surface', 'brand text on a card/panel'),
    ('--mf-color-brand-ink', '--mf-color-surface-sunken', 'brand text on a sunken block'),
    ('--mf-color-text-inverse', '--mf-color-brand', 'inverse text on a brand fill'),
    ('--mf-color-brand', '--mf-color-text-inverse', 'brand text on an inverse fill'),
    ('--mf-color-accent-ink', '--mf-color-accent', 'button text on an accent fill'),
    ('--mf-color-danger-ink', '--mf-color-danger', 'button text on a danger fill'),
    ('--mf-color-info', '--mf-color-info-soft', 'info alert / badge ink on its tint'),
    ('--mf-color-success', '--mf-color-success-soft', 'success ink on its tint'),
    ('--mf-color-warning', '--mf-color-warning-soft', 'warning ink on its tint'),
    ('--mf-color-danger', '--mf-color-danger-soft', 'danger ink on its tint'),
    ('--mf-state-draft', '--mf-color-neutral-soft', 'Draft badge ink on its tint'),
    ('--mf-state-inprogress', '--mf-color-info-soft', 'In progress badge ink on its tint'),
    ('--mf-state-reviewing', '--mf-color-warning-soft', 'Reviewing badge ink on its tint'),
    ('--mf-state-mastered', '--mf-color-success-soft', 'Mastered badge ink on its tint'),
)

UI_PAIRS = (
    ('--mf-color-border-strong', '--mf-color-bg', 'a control border on the background'),
    ('--mf-color-border-strong', '--mf-color-surface', 'a control border on a card'),
    ('--mf-color-accent', '--mf-color-surface', 'the focus ring on a card'),
)

TEXT_MIN = 4.5
UI_MIN = 3.0

_SELECTOR_LIGHT = ':root'
_SELECTOR_DARK = '[data-theme="dark"]'

_DECL = re.compile(r'(--mf-[a-z0-9-]+)\s*:\s*([^;]+);')
_VAR = re.compile(r'var\((--mf-[a-z0-9-]+)\)')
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

    The dark block re-declares only the colour tokens; the lifecycle
    ``--mf-state-*`` names (and everything else theme-independent) live in the
    light table only, so a miss falls back to it -- which is exactly how the
    cascade resolves them in the browser.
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
