"""Every design-system class an F5/F6 surface names must exist in the stylesheets.

frontend.md Phase F5 asks for on-brand auth and error screens, composed from the
``mf-*`` design system phases F2-F3 built. Phase F6 rebuilds the home hero and
the topics index from the next tier of primitives (``.mf-hero``, ``.mf-toolbar``,
``.mf-table``, ``.mf-pagination``). A template that names a class the CSS never
defines renders unstyled and fails silently: no exception, no 500, nothing for
ruff or djlint to catch, and axe cannot see a surface that was never applied.
This pins the join between the templates and the stylesheets in the deterministic
lane, so a renamed or mistyped class fails the suite instead of shipping.

The scan reads each phase's own templates. A class passed through an include's
``extra_class`` parameter (``extra_class="mf-hero__point-icon"``) is still caught,
because ``class="..."`` is a substring of ``extra_class="..."`` -- so the scan
covers both the class attributes a template writes and the ones it hands to a
component.
"""

import re
from pathlib import Path

from django.conf import settings

THEME_DIR = Path(settings.BASE_DIR) / 'theme'
CSS_DIR = THEME_DIR / 'static' / 'theme' / 'css'
ASSESSMENT_DIR = Path(settings.BASE_DIR) / 'assessment'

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


# The templates Phase F6 ships: the public hero and the topics index.
F6_TEMPLATES = (
    Path(settings.BASE_DIR) / 'learning_logs' / 'templates' / 'learning_logs' / 'index.html',
    Path(settings.BASE_DIR) / 'learning_logs' / 'templates' / 'learning_logs' / 'topics.html',
    Path(settings.BASE_DIR) / 'learning_logs' / 'templates' / 'learning_logs' / 'fragments' / '_topics_list.html',
)

SHELL_TEMPLATES = (
    THEME_DIR / 'templates' / 'theme' / 'base.html',
    THEME_DIR / 'templates' / 'theme' / 'components' / 'nav.html',
)


def _mf_classes_used(templates) -> set[str]:
    """Every ``mf-*`` token the given templates put in a ``class`` attribute."""
    used: set[str] = set()
    for path in templates:
        for value in re.findall(r'class="([^"]*)"', path.read_text()):
            used.update(value.split())
    return {name for name in used if name.startswith('mf-')}


def _mf_classes_defined() -> set[str]:
    """Every ``mf-*`` class selector the authored stylesheets define."""
    defined: set[str] = set()
    for path in sorted(CSS_DIR.glob('*.css')) + sorted(
        ASSESSMENT_DIR.joinpath('static').rglob('*.css')
    ):
        defined.update(re.findall(r'\.(mf-[a-z0-9_-]+)', path.read_text()))
    return defined


def _assert_only_defined_classes(templates) -> None:
    """Fail with the exact undefined class names, or pass."""
    used = _mf_classes_used(templates)
    # A broken scan must fail here, not pass vacuously by finding nothing.
    assert used, 'no mf-* classes found; the scan is broken, not the templates'
    undefined = sorted(used - _mf_classes_defined())
    assert not undefined, (
        'these mf-* classes are used by a surface but defined by no '
        f'stylesheet, so they style nothing: {undefined}'
    )


def test_the_f5_surfaces_use_only_design_system_classes():
    _assert_only_defined_classes(F5_TEMPLATES)


def test_the_f6_surfaces_use_only_design_system_classes():
    _assert_only_defined_classes(F6_TEMPLATES)


def test_the_shared_shell_uses_only_design_system_classes():
    _assert_only_defined_classes(SHELL_TEMPLATES)


F7_TEMPLATES = tuple(
    Path(settings.BASE_DIR) / 'learning_logs' / 'templates' / 'learning_logs' / name
    for name in (
        'new_topic.html', 'edit_topic.html', 'delete_topic.html', '_topic_field.html'
    )
)

F8_TEMPLATES = tuple(
    Path(settings.BASE_DIR) / 'learning_logs' / 'templates' / 'learning_logs' / name
    for name in (
        'new_entry.html', 'edit_entry.html', 'delete_entry.html',
        'delete_attachment.html', 'topic.html', '_markdown_editor.html',
    )
) + (
    Path(settings.BASE_DIR) / 'learning_logs' / 'templates' / 'learning_logs' / 'fragments' / '_entries_list.html',
)


def test_the_f7_surfaces_use_only_design_system_classes():
    _assert_only_defined_classes(F7_TEMPLATES)


def test_the_f8_surfaces_use_only_design_system_classes():
    _assert_only_defined_classes(F8_TEMPLATES)


ASSESSMENT_TEMPLATES = tuple(
    (ASSESSMENT_DIR / 'templates' / 'assessment' / name)
    for name in ('decks.html', 'deck.html', 'card_form.html', 'card_from_selection.html')
)


def test_assessment_surfaces_use_only_design_system_classes():
    _assert_only_defined_classes(ASSESSMENT_TEMPLATES)
