"""Shared token contrast and palette gates for Maarifa's forest-green theme."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from django.conf import settings

BASE_DIR = Path(settings.BASE_DIR)
CONTRAST_SCRIPT = BASE_DIR / 'bin' / 'check_theme_contrast.py'
TOKENS_CSS = BASE_DIR / 'theme' / 'static' / 'theme' / 'css' / 'tokens.css'
PYGMENTS_CSS = BASE_DIR / 'learning_logs' / 'static' / 'learning_logs' / 'pygments.css'


def _theme_tokens(selector: str) -> dict[str, str]:
    css = TOKENS_CSS.read_text(encoding='utf-8')
    match = re.search(rf'{re.escape(selector)}\s*\{{([^}}]+)\}}', css)
    assert match, f'{selector} theme block is missing'
    return dict(re.findall(r'(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6});', match.group(1)))


def test_contrast_gate_passes_and_covers_both_themes():
    result = subprocess.run([sys.executable, str(CONTRAST_SCRIPT)], capture_output=True,
                            text=True, cwd=BASE_DIR)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'LIGHT' in result.stdout and 'DARK' in result.stdout
    assert 'FAIL' not in result.stdout
    assert 'pass in both themes' in result.stdout


def test_primary_and_neutral_tokens_match_the_forest_green_palette():
    light = _theme_tokens(':root')
    dark = _theme_tokens('[data-theme="dark"]')
    assert light['--color-primary'] == '#1B4332'
    assert light['--color-primary-dark'] == '#163B2C'
    assert light['--color-surface'] == '#FFFFFF'
    assert light['--color-canvas'] == '#F5F8F4'
    assert dark['--color-primary'] == '#245236'
    assert dark['--color-surface'] == '#122219'
    for token in ('--color-ink', '--color-charcoal', '--color-surface', '--color-surface-alt', '--color-border'):
        red, green, blue = (int(dark[token][index:index + 2], 16) for index in (1, 3, 5))
        assert max(red, green, blue) - min(red, green, blue) < 25, f'{token} is not neutral: {dark[token]}'


def test_markdown_syntax_highlighting_uses_shared_theme_tokens():
    css = PYGMENTS_CSS.read_text(encoding='utf-8')
    assert not re.search(r'#[0-9a-f]{3,8}\b|(?:rgb|hsl)a?\(', css, re.I)
    assert 'var(--color-surface-alt)' in css
    assert 'var(--color-primary-dark)' in css
    assert 'var(--color-success)' in css
