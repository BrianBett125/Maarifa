from django.db import migrations


SETTINGS = {
    "backups.retain_days": (30, "int", "Number of days encrypted backup archives are retained."),
    "privacy.deletion_grace_days": (14, "int", "Grace period before permanent account deletion; 1 to 90 days."),
}


def seed(apps, schema_editor):
    Setting = apps.get_model("core", "Setting")
    Schedule = apps.get_model("core", "ScheduleConfig")
    for key, (value, value_type, description) in SETTINGS.items():
        Setting.objects.update_or_create(
            key=key,
            scope_type="global",
            scope_id=None,
            defaults={
                "value": value,
                "value_type": value_type,
                "is_secret": False,
                "description": description,
            },
        )
    Schedule.objects.update_or_create(
        name="privacy.backup",
        defaults={
            "task": "privacy.tasks.create_backup",
            "minute": "30",
            "hour": "2",
            "day_of_month": "*",
            "month_of_year": "*",
            "day_of_week": "*",
            "enabled": True,
            "description": "Create an encrypted PostgreSQL and private media backup and purge expired archives.",
        },
    )
    Schedule.objects.update_or_create(
        name="privacy.sweep",
        defaults={
            "task": "privacy.tasks.sweep_privacy",
            "minute": "*/15",
            "hour": "*",
            "day_of_month": "*",
            "month_of_year": "*",
            "day_of_week": "*",
            "enabled": True,
            "description": "Purge due deletion requests and retry privacy media cleanup.",
        },
    )


def unseed(apps, schema_editor):
    apps.get_model("core", "Setting").objects.filter(
        key__in=SETTINGS, scope_type="global", scope_id=None
    ).delete()
    apps.get_model("core", "ScheduleConfig").objects.filter(
        name__in=["privacy.backup", "privacy.sweep"]
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0047_g55_seed_sw_notifications"),
        ("privacy", "0001_initial"),
    ]
    operations = [migrations.RunPython(seed, unseed)]
