"""Backfill ``Entry.body_html`` from ``body_markdown`` (Phase 14).

The schema migration added ``body_html`` empty. Every pre-Phase-14 entry has its
Markdown body in ``body_markdown`` (the renamed ``text``), so this renders each
row through the pure Phase 13 pipeline and writes the sanitized HTML.

It calls ``core.rendering.render`` directly rather than ``core.config
.render_markdown``: the backfill must not depend on the ``editor.markdown_flavor``
``Setting`` row or the cache, and it must not go through ``Entry.save`` (whose
override imports the configuration engine). The flavor is pinned to GFM, the
value the schema seeds, so the result is deterministic regardless of any operator
override in force at migration time.
"""

from django.db import migrations

from core.rendering import MarkdownFlavor, render


def backfill_body_html(apps, schema_editor):
    Entry = apps.get_model('learning_logs', 'Entry')
    db_alias = schema_editor.connection.alias
    for entry in Entry.objects.using(db_alias).all().iterator():
        html = render(entry.body_markdown, MarkdownFlavor.GFM)
        Entry.objects.using(db_alias).filter(pk=entry.pk).update(body_html=html)


def clear_body_html(apps, schema_editor):
    Entry = apps.get_model('learning_logs', 'Entry')
    db_alias = schema_editor.connection.alias
    Entry.objects.using(db_alias).update(body_html='')


class Migration(migrations.Migration):

    dependencies = [
        ('learning_logs', '0005_entry_body_markdown'),
    ]

    operations = [
        migrations.RunPython(backfill_body_html, clear_body_html),
    ]
