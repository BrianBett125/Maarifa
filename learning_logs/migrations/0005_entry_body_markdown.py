# Phase 14: the entry body becomes Markdown. ``text`` is renamed to
# ``body_markdown`` (the author's source), a derived ``body_html`` column holds
# the sanitized render written by ``Entry.save``, and ``updated_at`` records the
# last change.

import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('learning_logs', '0004_entry_workflow_state_topic_workflow_state'),
    ]

    operations = [
        # Rename, not drop-and-add, so every existing entry keeps its body.
        migrations.RenameField(
            model_name='entry',
            old_name='text',
            new_name='body_markdown',
        ),
        migrations.AddField(
            model_name='entry',
            name='body_html',
            field=models.TextField(blank=True, editable=False, default=''),
            # The empty default only fills the rows that exist at migration time;
            # it is not kept, because the render is always derived on save.
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='entry',
            name='updated_at',
            field=models.DateTimeField(
                auto_now=True, default=django.utils.timezone.now
            ),
            preserve_default=False,
        ),
    ]
