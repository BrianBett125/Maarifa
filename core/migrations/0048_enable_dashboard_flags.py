from django.db import migrations

ENABLED_FLAGS = (
    "dashboard",
    "progress_charts",
    "streaks",
    "goals",
)


def enable_flags(apps, schema_editor):
    FeatureFlag = apps.get_model("core", "FeatureFlag")
    for key in ENABLED_FLAGS:
        FeatureFlag.objects.update_or_create(
            key=key,
            defaults={"enabled": True, "rollout": {}},
        )


def disable_flags(apps, schema_editor):
    FeatureFlag = apps.get_model("core", "FeatureFlag")
    FeatureFlag.objects.filter(key__in=ENABLED_FLAGS).update(enabled=False)


class Migration(migrations.Migration):
    dependencies = [("core", "0047_g55_seed_sw_notifications")]
    operations = [migrations.RunPython(enable_flags, disable_flags)]
