"""Phase F2 gate tests for the ``icon.html`` component include.

The include renders one Lucide icon as an SVG ``<use>`` reference into the
self-hosted sprite. These tests pin the three things a caller depends on: the
reference resolves to the sprite, the icon is hidden from assistive tech unless
it is given a label, and an extra class is appended without dropping the base
class.
"""

from __future__ import annotations

from django.template.loader import render_to_string

SPRITE_USE = '/static/theme/icons/lucide-sprite.svg#mf-icon-check'


def _icon(**context: str) -> str:
    return render_to_string('theme/components/icon.html', context)


def test_icon_renders_a_use_reference_into_the_sprite():
    html = _icon(name='check')
    assert f'<use href="{SPRITE_USE}">' in html
    assert 'class="mf-icon"' in html


def test_icon_without_a_label_is_hidden_from_assistive_tech():
    html = _icon(name='check')
    assert 'aria-hidden="true"' in html
    assert 'aria-label' not in html
    assert 'role="img"' not in html


def test_icon_with_a_label_exposes_that_name():
    html = _icon(name='check', label='Confirmed')
    assert 'role="img"' in html
    assert 'aria-label="Confirmed"' in html
    assert 'aria-hidden="true"' not in html


def test_extra_class_is_appended_after_the_base_class():
    html = _icon(name='check', extra_class='mf-icon--lg')
    assert 'class="mf-icon mf-icon--lg"' in html
