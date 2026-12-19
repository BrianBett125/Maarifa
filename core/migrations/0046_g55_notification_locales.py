"""Allow each notification message to have one row per language."""

from django.db import migrations, models
import core.values


class Migration(migrations.Migration):
    dependencies = [("core", "0045_g54_oauth_mfa")]

    operations = [
        migrations.AlterField(
            model_name="notificationtemplate",
            name="key",
            field=models.CharField(
                max_length=200,
                help_text="Namespaced slug identifying the message, for example 'reminder.due'.",
                validators=[core.values.validate_key],
            ),
        ),
        migrations.AddField(
            model_name="notificationtemplate",
            name="locale",
            field=models.CharField(
                choices=[("en", "English"), ("sw", "Kiswahili")],
                default="en",
                max_length=5,
            ),
        ),
        migrations.AddConstraint(
            model_name="notificationtemplate",
            constraint=models.UniqueConstraint(
                fields=("key", "locale"), name="notification_template_key_locale_uniq"
            ),
        ),
    ]
