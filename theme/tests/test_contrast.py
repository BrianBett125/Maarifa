"""Phase F3 gate: the token-contrast script, invoked exactly as CI invokes it.

frontend.md §5.2 and §9.2 make contrast a build gate: every text/background pair
at least 4.5:1, every UI boundary at least 3:1, checked in **both** themes, and
any regression fails the build. WCAG contrast is a fixed formula over the
literal token values in ``tokens.css``, so the check lives in a script
(``bin/check_theme_contrast.py``) and this test runs its real entry point -- the
same command CI runs -- rather than re-deriving the numbers. If the gate and the
test could disagree about what "passes" means, the gate would be theatre.

The script imports nothing from Django and touches no database; it reads
``tokens.css`` and prints one line per checked pair for each theme.
"""

from __future__ import annotations

import subprocess
import sys
import colorsys
import re
from pathlib import Path

from django.conf import settings

BASE_DIR = Path(settings.BASE_DIR)
CONTRAST_SCRIPT = BASE_DIR / 'bin' / 'check_theme_contrast.py'
TOKENS_CSS = BASE_DIR / 'theme' / 'static' / 'theme' / 'css' / 'tokens.css'
PYGMENTS_CSS = BASE_DIR / 'learning_logs' / 'static' / 'learning_logs' / 'pygments.css'
GREEN_ANCHORS = (
    '--mf-color-brand', '--mf-color-brand-hover', '--mf-color-accent',
    '--mf-color-accent-hover', '--mf-color-accent-soft', '--mf-color-bg',
    '--mf-color-surface', '--mf-color-surface-sunken', '--mf-color-border',
    '--mf-color-border-strong', '--mf-color-info', '--mf-color-info-soft',
)
GREEN_TINTED_NEUTRALS = (
    '--mf-color-text', '--mf-color-text-muted', '--mf-color-text-inverse',
    '--mf-color-brand-ink', '--mf-color-accent-ink', '--mf-color-sage',
    '--mf-color-sage-muted', '--mf-color-neutral', '--mf-color-neutral-soft',
)


def _theme_tokens(selector):
    css = TOKENS_CSS.read_text(encoding='utf-8')
    match = re.search(rf'{re.escape(selector)}\s*\{{([^}}]+)\}}', css)
    assert match, f'{selector} theme block is missing'
    return dict(re.findall(r'(--mf-[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6});', match.group(1)))


def test_contrast_gate_passes_and_covers_both_themes():
    """Exit 0 with a light and a dark report, and no pair below the bar.

    The exit code is the contract CI reads. The two extra assertions pin that
    the report actually measured both themes (a script that quietly checked only
    the light block would still exit 0) and that nothing printed ``FAIL``.
    """
    result = subprocess.run(
        [sys.executable, str(CONTRAST_SCRIPT)],
        capture_output=True,
        text=True,
        cwd=BASE_DIR,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'LIGHT' in result.stdout
    assert 'DARK' in result.stdout
    assert 'FAIL' not in result.stdout
    assert 'pass in both themes' in result.stdout


def test_brand_and_dark_surfaces_stay_in_the_forest_palette():
    light = _theme_tokens(':root')
    dark = _theme_tokens('[data-theme="dark"]')
    for token in ('--mf-color-brand', '--mf-color-brand-hover', '--mf-color-accent', '--mf-color-accent-hover'):
        red, green, blue = (int(light[token][index:index + 2], 16) for index in (1, 3, 5))
        hue = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)[0] * 360
        assert 90 <= hue <= 165, f'{token} is outside the green palette: {light[token]}'

    for token in GREEN_ANCHORS:
        red, green, blue = (int(dark[token][index:index + 2], 16) for index in (1, 3, 5))
        hue, saturation, _ = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
        assert 90 <= hue * 360 <= 165 and saturation >= 0.12, (
            f'{token} is not a green dark-theme color: {dark[token]}'
        )
    for token in GREEN_TINTED_NEUTRALS:
        red, green, blue = (int(dark[token][index:index + 2], 16) for index in (1, 3, 5))
        assert green >= blue, f'{token} has a blue cast in dark mode: {dark[token]}'


def test_markdown_syntax_highlighting_uses_shared_theme_tokens():
    css = PYGMENTS_CSS.read_text(encoding='utf-8')
    assert not re.search(r'#[0-9a-f]{3,8}\b|(?:rgb|hsl)a?\(', css, re.I)
    assert 'var(--mf-color-surface-sunken)' in css
    assert 'var(--mf-color-accent)' in css
    assert 'var(--mf-color-success)' in css
