from django.db import migrations


REVISION_BODY = (
    'Hi {{ user_name }},\n\n'
    'You have {{ card_count }} flashcards due in "{{ deck_title }}". A short '
    'review now will help keep them fresh.\n\n'
    'Start reviewing: {{ review_url }}\n\n'
    'Unsubscribe from study reminders: {{ unsubscribe_url }}\n'
)
REVISION_VARIABLES = [
    'card_count', 'deck_title', 'review_url', 'unsubscribe_url', 'user_name',
]


def seed(apps, schema_editor):
    Template = apps.get_model('core', 'NotificationTemplate')
    Schedule = apps.get_model('core', 'ScheduleConfig')
    Template.objects.get_or_create(
        key='reminder.due_review',
        defaults={
            'channel': 'email',
            'subject': '{{ card_count }} cards are ready to review',
            'body': REVISION_BODY,
            'variables': REVISION_VARIABLES,
            'is_active': True,
            'description': 'Due flashcard revision reminder with signed unsubscribe link.',
        },
    )
    Schedule.objects.filter(
        name='notifications.reminder_sweep',
        task='notifications.tasks.sweep_reminders',
    ).update(task='notifications.tasks.sweep_due_reviews')
    Schedule.objects.filter(
        name='notifications.reminder_sweep',
        task='notifications.tasks.sweep_due_reviews',
        description='Queue opt-in, verified-email goal reminders every 15 minutes.',
    ).update(description='Queue opt-in goal and due-review reminders every 15 minutes.')


def unseed(apps, schema_editor):
    # Keep the template row and any operator edits intact when rolling back.
    apps.get_model('core', 'ScheduleConfig').objects.filter(
        name='notifications.reminder_sweep',
        task='notifications.tasks.sweep_due_reviews',
    ).update(task='notifications.tasks.sweep_reminders')
    apps.get_model('core', 'ScheduleConfig').objects.filter(
        name='notifications.reminder_sweep',
        task='notifications.tasks.sweep_reminders',
        description='Queue opt-in goal and due-review reminders every 15 minutes.',
    ).update(description='Queue opt-in, verified-email goal reminders every 15 minutes.')


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0031_g24_notification_defaults'),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
