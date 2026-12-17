# F10 visual regression baselines

These are the active visual baselines for the Maarifa design system. The older
images and `../capture-manifest.json` remain as the historical pre-redesign
Bootstrap reference.

The F10 browser lane captures real Django templates with the shipped styles,
fonts, sprite, and JavaScript. Browser animations are disabled, reduced motion
is requested, dynamic dates are fixed, and the editor preview response is
stubbed with the same sanitized text used by its fixture.

| Image pair | Surface | Viewport |
|---|---|---:|
| `home-desktop.png`, `home-desktop-dark.png` | Public home, light and dark | 1440 × 1000 |
| `home-mobile.png`, `home-mobile-dark.png` | Public home, light and dark | 390 × 844 |
| `topics-desktop.png`, `topics-desktop-dark.png` | Topics table, light and dark | 1440 × 1000 |
| `topics-mobile.png`, `topics-mobile-dark.png` | Topics cards, light and dark | 390 × 844 |
| `topic-detail-mobile.png`, `topic-detail-mobile-dark.png` | Topic and entry controls, light and dark | 390 × 844 |
| `entry-editor-desktop.png`, `entry-editor-desktop-dark.png` | New entry editor, light and dark | 1440 × 1000 |
| `dashboard-mobile.png`, `dashboard-mobile-dark.png` | Learner dashboard, light and dark | 320 × 1000 |
| `dashboard-desktop.png`, `dashboard-desktop-dark.png` | Learner dashboard, light and dark | 1440 × 1000 |

The pixel comparison allows at most 0.5% changed pixels (a pixel counts when
its combined RGB delta is at least 24) and a mean RGB channel delta of 1.0.
Dimension changes always fail. Review every refreshed screenshot before
committing it.

To intentionally update the set after reviewing a design change:

```bash
UPDATE_VISUAL_BASELINES=1 .venv/bin/pytest theme/tests/test_visual_regression.py -m visual -q
```

Normal verification runs the same test without the environment variable:

```bash
.venv/bin/pytest theme/tests/test_visual_regression.py -m visual -q
```
