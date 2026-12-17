"""F10 screenshot baselines for the primary learner surfaces.

Baselines are screenshots of the real Django templates served with the
project's actual CSS, JS, fonts, and SVG sprite. The comparison runs in the same
Chromium page as the screenshot and tolerates small anti-aliasing differences
while rejecting structural or colour changes.

To intentionally refresh after a reviewed design change, run:

    UPDATE_VISUAL_BASELINES=1 .venv/bin/pytest \
      theme/tests/test_visual_regression.py -m visual -q
"""

from __future__ import annotations

import base64
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

BASELINE_DIR = Path(__file__).resolve().parents[2] / 'reference' / 'screenshots' / 'f10'
MAX_CHANGED_PIXEL_RATIO = 0.005
MAX_MEAN_CHANNEL_DELTA = 1.0

_LIGHT_SURFACES = (
    ('home_page', 'home-desktop.png', 1440, 1000),
    ('home_page', 'home-mobile.png', 390, 844),
    ('table_page', 'topics-desktop.png', 1440, 1000),
    ('table_page', 'topics-mobile.png', 390, 844),
    ('topic_lifecycle_page', 'topic-detail-mobile.png', 390, 844),
    ('entry_editor_visual_page', 'entry-editor-desktop.png', 1440, 1000),
    ('dashboard_page', 'dashboard-mobile.png', 320, 1000),
    ('dashboard_page', 'dashboard-desktop.png', 1440, 1000),
)
_DARK_SURFACES = tuple(
    (fixture_name, filename.removesuffix('.png') + '-dark.png', width, height)
    for fixture_name, filename, width, height in _LIGHT_SURFACES
)
_SURFACES = tuple((*surface, 'light') for surface in _LIGHT_SURFACES) + tuple(
    (*surface, 'dark') for surface in _DARK_SURFACES
)


def _compare_in_browser(page, actual_png: bytes, expected_png: bytes) -> dict:
    """Decode PNGs with the browser and return a small perceptual diff report."""
    actual = base64.b64encode(actual_png).decode('ascii')
    expected = base64.b64encode(expected_png).decode('ascii')
    return page.evaluate(
        """async ({actual, expected}) => {
          const load = (bytes) => new Promise((resolve, reject) => {
            const image = new Image();
            image.onload = () => resolve(image);
            image.onerror = reject;
            image.src = `data:image/png;base64,${bytes}`;
          });
          const [current, baseline] = await Promise.all([load(actual), load(expected)]);
          if (current.width !== baseline.width || current.height !== baseline.height) {
            return {
              width: current.width,
              height: current.height,
              baselineWidth: baseline.width,
              baselineHeight: baseline.height,
              changedPixelRatio: 1,
              meanChannelDelta: 255,
            };
          }
          const canvas = document.createElement('canvas');
          canvas.width = current.width;
          canvas.height = current.height;
          const context = canvas.getContext('2d', {willReadFrequently: true});
          context.drawImage(baseline, 0, 0);
          const before = context.getImageData(0, 0, canvas.width, canvas.height).data;
          context.clearRect(0, 0, canvas.width, canvas.height);
          context.drawImage(current, 0, 0);
          const after = context.getImageData(0, 0, canvas.width, canvas.height).data;
          let changedPixels = 0;
          let totalDelta = 0;
          const pixels = canvas.width * canvas.height;
          for (let pixel = 0; pixel < pixels; pixel += 1) {
            let pixelDelta = 0;
            for (let channel = 0; channel < 3; channel += 1) {
              const delta = Math.abs(after[pixel * 4 + channel] - before[pixel * 4 + channel]);
              pixelDelta += delta;
              totalDelta += delta;
            }
            if (pixelDelta >= 24) changedPixels += 1;
          }
          return {
            width: canvas.width,
            height: canvas.height,
            changedPixelRatio: changedPixels / pixels,
            meanChannelDelta: totalDelta / (pixels * 3),
          };
        }""",
        {'actual': actual, 'expected': expected},
    )


@pytest.mark.visual
@pytest.mark.parametrize(('fixture_name', 'filename', 'width', 'height', 'theme'), _SURFACES)
def test_primary_surfaces_match_the_visual_baseline(
    request, fixture_name, filename, width, height, theme
):
    page = request.getfixturevalue(fixture_name)
    page.set_viewport_size({'width': width, 'height': height})
    page.emulate_media(reduced_motion='reduce')
    page.locator('html').evaluate('(element, value) => { element.dataset.theme = value; }', theme)
    page.evaluate(
        '() => Promise.all(document.getAnimations().map(animation => '
        'animation.finished.catch(() => {})))'
    )
    page.evaluate('() => document.fonts.ready.then(() => true)')
    screenshot = page.screenshot(full_page=True, animations='disabled')

    baseline_path = BASELINE_DIR / filename
    if os.environ.get('UPDATE_VISUAL_BASELINES') == '1':
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_bytes(screenshot)
        return

    assert baseline_path.exists(), (
        f'Missing {baseline_path.relative_to(BASELINE_DIR.parents[1])}; '
        'review the page and refresh baselines with UPDATE_VISUAL_BASELINES=1.'
    )
    difference = _compare_in_browser(
        page, screenshot, baseline_path.read_bytes()
    )
    assert difference['changedPixelRatio'] <= MAX_CHANGED_PIXEL_RATIO, (
        f'{filename} changed {difference["changedPixelRatio"]:.3%} of pixels '
        f'(limit {MAX_CHANGED_PIXEL_RATIO:.3%}); mean channel delta '
        f'{difference["meanChannelDelta"]:.2f}. '
        f'Review the actual render, then intentionally refresh with '
        f'UPDATE_VISUAL_BASELINES=1. Metrics: {difference}'
    )
    assert difference['meanChannelDelta'] <= MAX_MEAN_CHANNEL_DELTA, (
        f'{filename} mean channel delta {difference["meanChannelDelta"]:.2f} '
        f'exceeds {MAX_MEAN_CHANNEL_DELTA:.2f}: {difference}'
    )
