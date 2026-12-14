"""Every design-system class an F5 surface names must exist in the stylesheets.

frontend.md Phase F5 asks for on-brand auth and error screens, composed from the
``mf-*`` design system phases F2-F3 built. A template that names a class the CSS
never defines renders unstyled and fails silently: no exception, no 500, nothing
for ruff or djlint to catch, and axe cannot see a surface that was never applied.
This pins the join between the templates and the stylesheets in the deterministic
lane, so a renamed or mistyped class fails the suite instead of shipping.

Scope is the surfaces Phase F5 owns. The app shell (F4) may add its own ``mf-*``
classes; covering those is the phase that adds them.
"""

import re
from pathlib import Path

from django.conf import settings

THEME_DIR = Path(settings.BASE_DIR) / 'theme'
CSS_DIR = THEME_DIR / 'static' / 'theme' / 'css'

# The templates Phase F5 ships: the two auth screens, their field partial, and
# the four error pages with their shared card.
F5_TEMPLATES = (
    Path(settings.BASE_DIR) / 'accounts' / 'templates' / 'registration' / 'login.html',
    Path(settings.BASE_DIR) / 'accounts' / 'templates' / 'registration' / 'register.html',
    Path(settings.BASE_DIR) / 'accounts' / 'templates' / 'registration' / '_field.html',
    THEME_DIR / 'templates' / 'theme' / 'error_card.html',
    THEME_DIR / 'templates' / '400.html',
    THEME_DIR / 'templates' / '403.html',
    THEME_DIR / 'templates' / '404.html',
    THEME_DIR / 'templates' / '500.html',
)


def _mf_classes_used() -> set[str]:
    """Every ``mf-*`` token the F5 templates put in a ``class`` attribute."""
    used: set[str] = set()
    for path in F5_TEMPLATES:
        for value in re.findall(r'class="([^"]*)"', path.read_text()):
            used.update(value.split())
    return {name for name in used if name.startswith('mf-')}


def _mf_classes_defined() -> set[str]:
    """Every ``mf-*`` class selector the authored stylesheets define."""
    defined: set[str] = set()
    for path in sorted(CSS_DIR.glob('*.css')):
        defined.update(re.findall(r'\.(mf-[a-z0-9_-]+)', path.read_text()))
    return defined


def test_the_f5_surfaces_use_only_design_system_classes():
    used = _mf_classes_used()
    # A broken scan must fail here, not pass vacuously by finding nothing.
    assert used, 'no mf-* classes found; the scan is broken, not the templates'
    undefined = sorted(used - _mf_classes_defined())
    assert not undefined, (
        'these mf-* classes are used by an F5 surface but defined by no '
        f'stylesheet, so they style nothing: {undefined}'
    )
