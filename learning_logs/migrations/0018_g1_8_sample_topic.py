from django.conf import settings
from django.db import migrations, models


def seed_sample_template(apps, schema_editor):
    EntryTemplate = apps.get_model('learning_logs', 'EntryTemplate')
    EntryTemplate.objects.get_or_create(
        owner=None,
        name='First learning note',
        defaults={
            'description': 'A gentle starting point for your first two notes.',
            'body_markdown': (
                '## The idea\n\nWhat did you learn?\n\n'
                '## One question\n\nWhat would you like to understand next?\n'
            ),
            'is_system': True,
        },
    )


def unseed_sample_template(apps, schema_editor):
    apps.get_model('learning_logs', 'EntryTemplate').objects.filter(
        owner__isnull=True, name='First learning note', is_system=True,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('learning_logs', '0017_entrytemplate'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='topic',
            name='is_sample',
            field=models.BooleanField(
                default=False,
                help_text='Created by the first-run sample action.',
            ),
        ),
        migrations.AddConstraint(
            model_name='topic',
            constraint=models.UniqueConstraint(
                fields=('owner',),
                condition=models.Q(is_sample=True, deleted_at__isnull=True),
                name='topic_owner_one_live_sample',
            ),
        ),
        migrations.RunPython(seed_sample_template, unseed_sample_template),
    ]
