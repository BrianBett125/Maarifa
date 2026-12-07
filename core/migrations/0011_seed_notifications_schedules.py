"""Phase 11: seed the initial notification templates and beat schedules.

Message wording and job cadence are data (plan §1.4), so the rows a later release
will turn on are created here, inert, in the phase that introduces the tables --
the same shape Phase 8 uses for feature flags. Every template is ``is_active=
False`` and every schedule is ``enabled=False``, so nothing fires and nothing
renders until the phase that owns the behavior flips the row on:

* ``reminder.due`` / ``reminder.revision`` -- study and revision reminders
  (Phases 33 and 59), delivered through ``services/notifications``.
* ``report.weekly`` -- the weekly progress report (Phase 26 area).
* ``analytics.rollup`` -- the nightly daily-aggregate rollup (Phase 26).
* ``analytics.weekly_report`` -- the weekly report job.
* ``notifications.reminder_sweep`` -- the reminder sweep (Phase 33).
* ``platform.backup`` -- the scheduled backup (Phase 74).

The template bodies here are illustrative defaults an operator edits in the
admin; the ``variables`` list is exactly the placeholders the body uses, which
``core.notifications.validate_template`` enforces. The schedule ``task`` paths
name the owning phase's task; a disabled row is never read by
``core.beat.load_beat_schedule``, so a path that does not exist yet is inert
until its phase enables it.
"""

from django.db import migrations

# (key, channel, subject, body, variables, description)
TEMPLATES = [
    (
        'reminder.due',
        'email',
        'Time to revisit {{ topic_title }}',
        (
            'Hi {{ user_name }},\n\n'
            'Your topic "{{ topic_title }}" is due for a review. A few minutes '
            'today keeps it from fading.\n\n'
            'Open Maarifa to pick it up.\n'
        ),
        ['topic_title', 'user_name'],
        'Study reminder for a due topic (Phase 33).',
    ),
    (
        'reminder.revision',
        'email',
        '{{ card_count }} cards are due for revision',
        (
            'Hi {{ user_name }},\n\n'
            'You have {{ card_count }} cards ready for revision in '
            '"{{ deck_title }}". A short session now keeps them in memory.\n'
        ),
        ['card_count', 'deck_title', 'user_name'],
        'Revision reminder for due flashcards (Phase 59).',
    ),
    (
        'report.weekly',
        'email',
        'Your week on Maarifa',
        (
            'Hi {{ user_name }},\n\n'
            'This week you added {{ entries_added }} entries and studied '
            '{{ minutes_studied }} minutes across {{ topics_touched }} topics. '
            'Keep the streak going.\n'
        ),
        ['entries_added', 'minutes_studied', 'topics_touched', 'user_name'],
        'Weekly progress report (Phase 26 area).',
    ),
]

# (name, task, minute, hour, day_of_month, month_of_year, day_of_week, description)
SCHEDULES = [
    (
        'analytics.rollup',
        'analytics.tasks.rollup_daily_aggregates',
        '30',
        '2',
        '*',
        '*',
        '*',
        'Nightly daily-aggregate rollup (Phase 26).',
    ),
    (
        'analytics.weekly_report',
        'analytics.tasks.send_weekly_report',
        '0',
        '7',
        '*',
        '*',
        '1',
        'Weekly progress report job (Phase 26 area).',
    ),
    (
        'notifications.reminder_sweep',
        'productivity.tasks.sweep_reminders',
        '15',
        '*',
        '*',
        '*',
        '*',
        'Hourly reminder sweep (Phase 33).',
    ),
    (
        'platform.backup',
        'platform.tasks.backup',
        '0',
        '3',
        '*',
        '*',
        '*',
        'Daily database and media backup (Phase 74).',
    ),
]


def seed_notifications_and_schedules(apps, schema_editor):
    NotificationTemplate = apps.get_model('core', 'NotificationTemplate')
    ScheduleConfig = apps.get_model('core', 'ScheduleConfig')

    for key, channel, subject, body, variables, description in TEMPLATES:
        NotificationTemplate.objects.update_or_create(
            key=key,
            defaults={
                'channel': channel,
                'subject': subject,
                'body': body,
                'variables': variables,
                'is_active': False,
                'description': description,
            },
        )

    for (
        name,
        task,
        minute,
        hour,
        day_of_month,
        month_of_year,
        day_of_week,
        description,
    ) in SCHEDULES:
        ScheduleConfig.objects.update_or_create(
            name=name,
            defaults={
                'task': task,
                'minute': minute,
                'hour': hour,
                'day_of_month': day_of_month,
                'month_of_year': month_of_year,
                'day_of_week': day_of_week,
                'enabled': False,
                'description': description,
            },
        )


def unseed_notifications_and_schedules(apps, schema_editor):
    NotificationTemplate = apps.get_model('core', 'NotificationTemplate')
    ScheduleConfig = apps.get_model('core', 'ScheduleConfig')
    NotificationTemplate.objects.filter(
        key__in=[row[0] for row in TEMPLATES]
    ).delete()
    ScheduleConfig.objects.filter(name__in=[row[0] for row in SCHEDULES]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0010_notification_schedule'),
    ]

    operations = [
        migrations.RunPython(
            seed_notifications_and_schedules,
            unseed_notifications_and_schedules,
        ),
    ]
