"""Phase 14: the entry body is Markdown with a derived sanitized render.

Phase 14 renames ``Entry.text`` to ``body_markdown`` and adds ``body_html`` (the
sanitized render written by ``Entry.save``) plus ``updated_at``. These tests pin
the three things that can silently break:

* the render is kept in step with the Markdown on every save path, including a
  partial ``update_fields`` save (a stale ``body_html`` is invisible until a
  template renders it, so a bug here ships silently);
* the render goes through the Phase 13 sanitizer, so a stored markup payload
  lands inert rather than as a stored XSS;
* the data migration fills ``body_html`` for rows that predate the column.

The migration itself is applied on every test run (pytest creates the database
from scratch), so 0005 and 0006 are exercised for real. The backfill's effect on
non-empty data is checked by calling the migration function directly against a
row whose ``body_html`` was blanked, which is the exact state a pre-Phase-14 row
is in after 0005.
"""

import importlib
from datetime import datetime, timezone as dt_timezone
from unittest import mock

import pytest
from django.apps import apps as django_apps
from django.contrib.auth.models import User
from django.db import connection

import django.utils.timezone as django_timezone
from core.rendering import MarkdownFlavor, render
from learning_logs.forms import EntryForm
from learning_logs.models import Entry, Topic

# The data migration's module name starts with a digit, so it is imported by
# string rather than by ``import``.
_backfill = importlib.import_module(
    'learning_logs.migrations.0006_backfill_entry_body_html'
)


@pytest.fixture
def user(db):
    return User.objects.create_user(username='alice', password='alice-pass-123')


@pytest.fixture
def topic(user):
    return Topic.objects.create(text='Chess', owner=user)


# --- body_html stays in step with body_markdown -----------------------------


def test_body_html_is_the_sanitized_render_on_create(topic):
    entry = Entry.objects.create(topic=topic, body_markdown='# Title\n\nA *body*.')
    assert entry.body_html == render('# Title\n\nA *body*.', MarkdownFlavor.GFM)
    assert '<h1' in entry.body_html
    assert '<em>body</em>' in entry.body_html


def test_body_html_follows_the_markdown_on_edit(topic):
    entry = Entry.objects.create(topic=topic, body_markdown='first')
    entry.body_markdown = 'second'
    entry.save()
    entry.refresh_from_db()
    assert entry.body_html == render('second', MarkdownFlavor.GFM)


def test_partial_save_that_names_body_markdown_refreshes_body_html(topic):
    entry = Entry.objects.create(topic=topic, body_markdown='first')
    entry.body_markdown = 'second'
    entry.save(update_fields=['body_markdown'])
    entry.refresh_from_db()
    assert entry.body_html == render('second', MarkdownFlavor.GFM)


def test_partial_save_without_body_markdown_leaves_the_row_consistent(topic):
    # A partial save that does not write body_markdown must not write a render
    # derived from an unsaved in-memory body: that would leave the stored
    # markdown and its render out of step.
    entry = Entry.objects.create(topic=topic, body_markdown='first')
    original_html = entry.body_html
    entry.body_markdown = 'second'
    entry.save(update_fields=['date_added'])
    entry.refresh_from_db()
    assert entry.body_markdown == 'first'
    assert entry.body_html == original_html
    assert entry.body_html == render('first', MarkdownFlavor.GFM)


def test_empty_update_fields_writes_nothing_of_the_body(topic):
    entry = Entry.objects.create(topic=topic, body_markdown='first')
    original_html = entry.body_html
    entry.body_markdown = 'second'
    entry.save(update_fields=[])
    entry.refresh_from_db()
    assert entry.body_markdown == 'first'
    assert entry.body_html == original_html


# --- the render is sanitized ------------------------------------------------


def test_markup_payload_in_the_body_lands_inert(topic):
    entry = Entry.objects.create(
        topic=topic, body_markdown='<script>alert(1)</script>\n\nSafe.'
    )
    assert '<script' not in entry.body_html.lower()
    assert 'alert(1)' not in entry.body_html
    assert 'Safe.' in entry.body_html


# --- the model surface ------------------------------------------------------


def test_body_html_is_derived_and_not_form_editable():
    field = Entry._meta.get_field('body_html')
    assert field.editable is False
    assert field.blank is True


def test_entry_form_keeps_markdown_and_manual_tags_as_its_only_fields():
    assert set(EntryForm().fields) == {'title', 'body_markdown', 'tag_names', 'version'}
    assert 'tag_names' not in {field.name for field in Entry._meta.fields}


def test_updated_at_advances_on_save(topic):
    first = datetime(2026, 1, 1, 12, 0, tzinfo=dt_timezone.utc)
    second = datetime(2026, 1, 2, 12, 0, tzinfo=dt_timezone.utc)
    with mock.patch.object(django_timezone, 'now', return_value=first):
        entry = Entry.objects.create(topic=topic, body_markdown='a')
    assert entry.updated_at == first
    with mock.patch.object(django_timezone, 'now', return_value=second):
        entry.body_markdown = 'b'
        entry.save()
    entry.refresh_from_db()
    assert entry.updated_at == second


# --- the backfill -----------------------------------------------------------


class _FakeSchemaEditor:
    """Just enough of a schema editor for the migration's ``connection.alias``."""

    connection = connection


def test_backfill_populates_body_html_for_a_row_that_predates_the_column(topic):
    entry = Entry.objects.create(topic=topic, body_markdown='# Title\n\nBody.')
    # A pre-Phase-14 row arrives with an empty derived column, which is exactly
    # the state 0005 leaves it in.
    Entry.objects.filter(pk=entry.pk).update(body_html='')

    _backfill.backfill_body_html(django_apps, _FakeSchemaEditor())

    entry.refresh_from_db()
    assert entry.body_html == render('# Title\n\nBody.', MarkdownFlavor.GFM)
    assert '<h1' in entry.body_html


def test_backfill_reverse_clears_body_html(topic):
    entry = Entry.objects.create(topic=topic, body_markdown='Body.')
    _backfill.clear_body_html(django_apps, _FakeSchemaEditor())
    entry.refresh_from_db()
    assert entry.body_html == ''
