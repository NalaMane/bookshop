from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0003_profile_house_number_and_country")]

    operations = [
        migrations.AlterField(
            model_name="profile",
            name="house_number",
            field=models.CharField(blank=True, db_default="", default="", max_length=10, verbose_name="House number"),
        ),
        migrations.AlterField(
            model_name="profile",
            name="country",
            field=models.CharField(blank=True, db_default="", default="", max_length=2),
        ),
    ]
