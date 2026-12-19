"""Seed Swahili variants for built-in transactional and learning messages."""

from django.db import migrations


TRANSLATIONS = {
    "email.verify": (
        "Thibitisha anwani yako ya barua pepe ya Maarifa",
        "Habari {{ user_name }},\n\nThibitisha anwani yako ya barua pepe kwa vikumbusho vya kujifunza: {{ verify_url }}\n\nKama hukuomba ujumbe huu, unaweza kuupuuza.\n",
    ),
    "reminder.due": (
        "Wakati wa kurudia {{ topic_title }}",
        "Habari {{ user_name }},\n\nBado unaweza kutimiza lengo lako la kujifunza leo. Tumia dakika chache kwenye {{ topic_title }}.\n\nAcha kupokea vikumbusho: {{ unsubscribe_url }}\n",
    ),
    "reminder.due_review": (
        "Kadi {{ card_count }} ziko tayari kurudiwa",
        "Habari {{ user_name }},\n\nKuna kadi {{ card_count }} tayari kurudiwa katika {{ deck_title }}. Kipindi kifupi sasa kitakusaidia kuzikumbuka.\n\nFungua Maarifa ili uanze: {{ review_url }}\n\nAcha kupokea vikumbusho: {{ unsubscribe_url }}\n",
    ),
    "report.weekly": (
        "Wiki yako kwenye Maarifa",
        "Habari {{ user_name }},\n\nWiki hii umeongeza maingizo {{ entries_added }} na kujifunza kwa dakika {{ minutes_studied }} katika mada {{ topics_touched }}. Endelea na mfululizo wako.\n",
    ),
}


def seed(apps, schema_editor):
    Template = apps.get_model("core", "NotificationTemplate")
    for key, (subject, body) in TRANSLATIONS.items():
        english = Template.objects.filter(key=key, locale="en").first()
        if english is None:
            continue
        Template.objects.update_or_create(
            key=key,
            locale="sw",
            defaults={
                "channel": english.channel,
                "subject": subject,
                "body": body,
                "variables": english.variables,
                "is_active": english.is_active,
                "description": english.description,
            },
        )


def unseed(apps, schema_editor):
    apps.get_model("core", "NotificationTemplate").objects.filter(
        locale="sw", key__in=TRANSLATIONS
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0046_g55_notification_locales"), ("analytics", "0004_seed_reports")]
    operations = [migrations.RunPython(seed, unseed)]
