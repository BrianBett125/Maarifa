"""Enforce one system template per translation key and locale."""

from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("learning_logs", "0021_g55_entry_template_locales")]

    operations = [
        migrations.AddConstraint(
            model_name="entrytemplate",
            constraint=models.UniqueConstraint(
                condition=Q(is_system=True) & ~Q(translation_key=""),
                fields=("translation_key", "locale"),
                name="system_entry_template_translation_locale_uniq",
            ),
        ),
    ]
