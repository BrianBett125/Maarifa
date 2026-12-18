"""Eval the contrast of dark-theme roadmap action colors against the canvas."""

import re
from pathlib import Path

import pytest


CSS = Path(__file__).parents[2] / 'paths/static/paths/paths.css'
BACKGROUND = '#0b1710'


def _luminance(color):
    channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _ratio(first, second):
    lighter, darker = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


@pytest.mark.eval
def test_dark_theme_path_action_colors_meet_wcag_text_contrast():
    css = CSS.read_text(encoding='utf-8')
    selectors = (
        '.btn-outline-primary', '.btn-outline-secondary', '.btn-outline-danger',
    )

    for selector in selectors:
        match = re.search(
            rf'\[data-theme="dark"\] \.mf-paths {re.escape(selector)}\s*\{{([^}}]+)\}}',
            css,
        )
        assert match, f'missing dark-theme color rule for {selector}'
        color = re.search(r'\bcolor:\s*(#[0-9a-fA-F]{6})', match.group(1))
        assert color, f'missing explicit text color for {selector}'
        assert _ratio(color.group(1), BACKGROUND) >= 4.5, (
            f'{selector} contrast is below 4.5:1'
        )
