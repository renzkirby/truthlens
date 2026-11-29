from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0115_community_report_reason_taxonomy"),
    ]

    operations = [
        migrations.AddField(
            model_name="verificationrun",
            name="progress_stage",
            field=models.CharField(
                choices=[
                    ("QUEUED", "Queued"),
                    ("UNDERSTANDING_CLAIM", "Understanding claim"),
                    ("CHECKING_FACT_CHECKS", "Checking fact-checks"),
                    ("SEARCHING_SOURCES", "Searching sources"),
                    ("REVIEWING_EVIDENCE", "Reviewing evidence"),
                    ("FINALIZING_RESULT", "Finalizing result"),
                ],
                default="QUEUED",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="verificationrun",
            name="cancel_requested_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
