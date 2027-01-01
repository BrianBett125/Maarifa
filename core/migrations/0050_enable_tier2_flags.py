from django.db import migrations

TIER2_FLAGS = (
    "attachments",
    "exports",
    "imports",
    "rest_api",
    "pwa",
    "offline_mode",
)


def enable_flags(apps, schema_editor):
    FeatureFlag = apps.get_model("core", "FeatureFlag")
    for key in TIER2_FLAGS:
        FeatureFlag.objects.update_or_create(
            key=key,
            defaults={"enabled": True, "rollout": {}},
        )


def disable_flags(apps, schema_editor):
    FeatureFlag = apps.get_model("core", "FeatureFlag")
    FeatureFlag.objects.filter(key__in=TIER2_FLAGS).update(enabled=False)


class Migration(migrations.Migration):
    dependencies = [("core", "0049_enable_tier1_flags")]
    operations = [migrations.RunPython(enable_flags, disable_flags)]
