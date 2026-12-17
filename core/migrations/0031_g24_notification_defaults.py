from django.db import migrations


QUIET_HOURS = {"start": "21:00", "end": "07:00"}
TEMPLATES = {
    "email.verify": {
        "channel": "email",
        "subject": "Verify your Maarifa email address",
        "body": "Hi {{ user_name }},\n\nConfirm your email address for study reminders: {{ verify_url }}\n\nIf you did not request this, you can ignore this message.\n",
        "variables": ["user_name", "verify_url"],
        "description": "One-time signed email verification message for G2.4.",
    },
    "reminder.due": {
        "channel": "email",
        "subject": "Time to revisit {{ topic_title }}",
        "body": "Hi {{ user_name }},\n\nYour goal to study today is still within reach. Spend a few minutes on {{ topic_title }}.\n\nUnsubscribe from reminders: {{ unsubscribe_url }}\n",
        "variables": ["topic_title", "user_name", "unsubscribe_url"],
        "description": "Goal study reminder with signed unsubscribe link.",
    },
}


def seed(apps, schema_editor):
    Setting = apps.get_model("core", "Setting")
    Template = apps.get_model("core", "NotificationTemplate")
    Schedule = apps.get_model("core", "ScheduleConfig")
    for key, value, value_type, description in [
        (
            "notifications.reminder_time",
            "19:00",
            "str",
            "Local wall-clock time for daily study reminders.",
        ),
        (
            "notifications.quiet_hours",
            QUIET_HOURS,
            "json",
            "Quiet-hour interval in the user local time zone.",
        ),
    ]:
        Setting.objects.update_or_create(
            key=key,
            scope_type="global",
            scope_id=None,
            defaults={
                "value": value,
                "value_type": value_type,
                "description": description,
            },
        )
    for key, values in TEMPLATES.items():
        Template.objects.update_or_create(
            key=key,
            defaults={**values, "is_active": True},
        )
    Schedule.objects.update_or_create(
        name="notifications.reminder_sweep",
        defaults={
            "task": "notifications.tasks.sweep_reminders",
            "minute": "*/15",
            "hour": "*",
            "day_of_month": "*",
            "month_of_year": "*",
            "day_of_week": "*",
            "enabled": True,
            "description": "Queue opt-in, verified-email goal reminders every 15 minutes.",
        },
    )


def unseed(apps, schema_editor):
    apps.get_model("core", "Setting").objects.filter(
        key__in=["notifications.reminder_time", "notifications.quiet_hours"],
        scope_type="global",
        scope_id__isnull=True,
    ).delete()
    apps.get_model("core", "NotificationTemplate").objects.filter(
        key="email.verify"
    ).delete()
    # The G2.3 seed owns the original reminder template. Keep it but restore its
    # original inactive flag so rolling back G2.4 does not remove prior data.
    apps.get_model("core", "NotificationTemplate").objects.filter(
        key="reminder.due"
    ).update(
        is_active=False,
        body='Hi {{ user_name }},\n\nYour topic "{{ topic_title }}" is due for a review. A few minutes today keeps it from fading.\n\nOpen Maarifa to pick it up.\n',
        variables=["topic_title", "user_name"],
    )
    apps.get_model("core", "ScheduleConfig").objects.filter(
        name="notifications.reminder_sweep"
    ).update(
        task="productivity.tasks.sweep_reminders",
        enabled=False,
        description="Hourly reminder sweep (Phase 33).",
    )


class Migration(migrations.Migration):
    dependencies = [("core", "0030_g23_learning_goals")]
    operations = [migrations.RunPython(seed, unseed)]
