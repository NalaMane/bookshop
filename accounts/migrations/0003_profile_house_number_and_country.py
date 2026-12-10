import re

from django.db import migrations, models


STREET_WITH_NUMBER = re.compile(
    r"(?P<street>.+?)\s+(?P<number>\d{1,4}\s?[a-zA-Z]?(?:\s?[-/]\s?\d{1,4}\s?[a-zA-Z]?)?)"
)


def split_house_numbers(apps, schema_editor):
    profiles = apps.get_model("accounts", "Profile").objects.using(schema_editor.connection.alias)
    for profile in profiles.exclude(street="").iterator():
        match = STREET_WITH_NUMBER.fullmatch(profile.street.strip())
        if match and len(match["number"]) <= 10:
            profiles.filter(pk=profile.pk).update(street=match["street"].strip(), house_number=match["number"])


def join_house_numbers(apps, schema_editor):
    profiles = apps.get_model("accounts", "Profile").objects.using(schema_editor.connection.alias)
    for profile in profiles.exclude(house_number="").iterator():
        profiles.filter(pk=profile.pk).update(street=f"{profile.street} {profile.house_number}".strip()[:200])


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_split_address")]

    operations = [
        migrations.AddField(
            model_name="profile",
            name="house_number",
            field=models.CharField(blank=True, max_length=10, verbose_name="House number"),
        ),
        migrations.AddField(
            model_name="profile",
            name="country",
            field=models.CharField(blank=True, max_length=2),
        ),
        migrations.AlterField(
            model_name="profile",
            name="street",
            field=models.CharField(blank=True, max_length=200),
        ),
        migrations.AlterField(
            model_name="profile",
            name="postal_code",
            field=models.CharField(blank=True, max_length=10, verbose_name="Postal code"),
        ),
        migrations.RunPython(split_house_numbers, join_house_numbers),
    ]
