from django.db import migrations

TIER1_FLAGS = (
    # Writing & organization (G0/G1)
    "rich_editor",
    "tags",
    "trash",
    "version_history",
    "entry_templates",
    "internal_links",
    "collections",
    "bookmarks",
    "onboarding",
    # Discovery (G1.3)
    "search",
    "command_palette",
    # Learning & retention (G3)
    "roadmaps",
    "study_schedules",
    "flashcards",
    "quizzes",
    "self_assessment",
    # Productivity (G5.7)
    "tasks",
    "pomodoro",
    "calendar",
    # Insights (G2.5)
    "weekly_reports",
)


def enable_flags(apps, schema_editor):
    FeatureFlag = apps.get_model("core", "FeatureFlag")
    for key in TIER1_FLAGS:
        FeatureFlag.objects.update_or_create(
            key=key,
            defaults={"enabled": True, "rollout": {}},
        )


def disable_flags(apps, schema_editor):
    FeatureFlag = apps.get_model("core", "FeatureFlag")
    FeatureFlag.objects.filter(key__in=TIER1_FLAGS).update(enabled=False)


class Migration(migrations.Migration):
    dependencies = [("core", "0048_enable_dashboard_flags")]
    operations = [migrations.RunPython(enable_flags, disable_flags)]
