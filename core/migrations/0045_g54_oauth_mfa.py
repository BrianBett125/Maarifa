"""Seed G5.4 rollout switches and role-based MFA policy."""

from django.db import migrations


FLAGS = {
    "oauth": "Google and GitHub OAuth sign-in.",
    "mfa": "Authenticator app MFA and recovery codes.",
}


def seed(apps, schema_editor):
    FeatureFlag = apps.get_model("core", "FeatureFlag")
    Setting = apps.get_model("core", "Setting")
    for key, description in FLAGS.items():
        FeatureFlag.objects.update_or_create(
            key=key,
            defaults={"enabled": False, "rollout": {}, "description": description},
        )
    Setting.objects.update_or_create(
        key="mfa.required_roles",
        scope_type="global",
        scope_id=None,
        defaults={
            "value": ["moderator"],
            "value_type": "json",
            "is_secret": False,
            "description": "Roles required to enroll in and use MFA.",
        },
    )


def unseed(apps, schema_editor):
    apps.get_model("core", "FeatureFlag").objects.filter(key__in=FLAGS).delete()
    apps.get_model("core", "Setting").objects.filter(
        key="mfa.required_roles", scope_type="global", scope_id=None
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0044_g53_pwa_defaults")]
    operations = [migrations.RunPython(seed, unseed)]
