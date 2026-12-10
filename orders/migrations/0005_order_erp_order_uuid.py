from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("orders", "0004_remove_erp_order_id_uniqueness")]

    operations = [
        migrations.AddField(
            model_name="order",
            name="erp_order_uuid",
            field=models.UUIDField(blank=True, null=True, unique=True),
        ),
    ]
