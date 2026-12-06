from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("api", "0126_landing_page_showcase")]

    operations = [
        migrations.AddField(
            model_name="claim",
            name="confidence_breakdown",
            field=models.JSONField(blank=True, editable=False, null=True),
        ),
    ]
