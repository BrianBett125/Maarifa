"""Add locale-specific rows for system writing templates."""

from django.db import migrations, models


TRANSLATIONS = (
    (
        "cornell_notes",
        "Cornell notes",
        "Madoke ya Cornell",
        "Panga madoke ya darasani katika maelezo, vidokezo na muhtasari mfupi.",
        "Madoke ya darasani yawe na maelezo, maswali ya kukumbusha na muhtasari.",
        "# Maelezo\n\n\n## Vidokezo\n\n\n## Muhtasari\n",
    ),
    (
        "feynman",
        "Feynman technique",
        "Mbinu ya Feynman",
        "Eleza wazo kwa lugha rahisi, tambua mapengo na boresha maelezo yako.",
        "Eleza wazo kwa lugha rahisi, tafuta mapengo kisha boresha maelezo.",
        "# Dhana\n\n## Ieleze kwa urahisi\n\n\n## Nilipokwama\n\n\n## Maelezo yaliyoboreshwa\n",
    ),
    (
        "daily_log",
        "Daily learning log",
        "Kumbukumbu ya kujifunza kila siku",
        "Andika ulichojifunza, ulichojizoeza na unachotaka kurudia leo.",
        "Rekodi ulichojifunza, mazoezi uliyofanya na maswali ya kurudia.",
        "# Nilichojifunza leo\n\n## Mawazo muhimu\n\n## Mazoezi niliyofanya\n\n## Maswali ya kurudia\n",
    ),
    (
        "code_example",
        "Code snippet and explanation",
        "Mfano wa msimbo na maelezo",
        "Hifadhi mfano mfupi wa msimbo, kusudi lake, hatua na hali za pembeni.",
        "Hifadhi mfano wa msimbo pamoja na madhumuni, hatua na hali maalum.",
        "# Mfano wa msimbo\n\n```text\n\n```\n\n## Unachofanya\n\n## Jinsi unavyofanya kazi\n\n## Hali za pembeni\n",
    ),
    (
        "book_notes",
        "Book notes",
        "Madoke ya kitabu",
        "Rekodi hoja kuu, dondoo muhimu na uhusiano unaouona.",
        "Andika hoja kuu za kitabu, dondoo za kukumbuka na maswali yako.",
        "# Kitabu na mwandishi\n\n## Hoja kuu\n\n## Mawazo muhimu\n\n## Dondoo za kukumbuka\n\n## Uhusiano na maswali\n",
    ),
    (
        "problem_solution",
        "Problem and solution",
        "Tatizo na suluhisho",
        "Anza na tatizo, kusanya ushahidi, pendekeza suluhisho na ulipime.",
        "Fafanua tatizo, ushahidi, suluhisho na ukaguzi wake.",
        "# Tatizo\n\n## Taarifa zinazojulikana\n\n## Mbinu\n\n## Suluhisho\n\n## Uthibitishaji\n\n## Maswali yaliyobaki\n",
    ),
)


def seed_sw_templates(apps, schema_editor):
    Template = apps.get_model("learning_logs", "EntryTemplate")
    for key, name, sw_name, description, sw_description, body in TRANSLATIONS:
        row = Template.objects.filter(
            is_system=True, owner__isnull=True, name=name, locale="en"
        ).first()
        if row:
            row.translation_key = key
            row.save(update_fields=["translation_key"])
        Template.objects.update_or_create(
            translation_key=key,
            locale="sw",
            defaults={
                "owner": None,
                "name": sw_name,
                "description": sw_description,
                "body_markdown": body,
                "is_system": True,
            },
        )
    first_note = Template.objects.filter(
        is_system=True, owner__isnull=True, name="First learning note", locale="en"
    ).first()
    if first_note:
        first_note.translation_key = "first_learning_note"
        first_note.save(update_fields=["translation_key"])
        Template.objects.update_or_create(
            translation_key="first_learning_note",
            locale="sw",
            defaults={
                "owner": None,
                "name": "Doke la kwanza",
                "description": "Mwanzo mwepesi wa kuandika madoke yako mawili ya kwanza.",
                "body_markdown": (
                    "## Wazo\n\nUmejifunza nini?\n\n"
                    "## Swali moja\n\nUngependa kuelewa nini baadaye?\n"
                ),
                "is_system": True,
            },
        )


def unseed_sw_templates(apps, schema_editor):
    Template = apps.get_model("learning_logs", "EntryTemplate")
    Template.objects.filter(
        is_system=True, owner__isnull=True, locale="sw",
        translation_key__in=[row[0] for row in TRANSLATIONS] + ["first_learning_note"],
    ).delete()
    Template.objects.filter(
        translation_key__in=[row[0] for row in TRANSLATIONS] + ["first_learning_note"]
    ).update(
        translation_key=""
    )


class Migration(migrations.Migration):
    dependencies = [
        ("learning_logs", "0020_contenttag_status"),
        ("core", "0046_g55_notification_locales"),
    ]

    operations = [
        migrations.AddField(
            model_name="entrytemplate",
            name="translation_key",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.AddField(
            model_name="entrytemplate",
            name="locale",
            field=models.CharField(
                choices=[("en", "English"), ("sw", "Kiswahili")],
                default="en",
                max_length=5,
            ),
        ),
        migrations.RunPython(seed_sw_templates, unseed_sw_templates),
    ]
