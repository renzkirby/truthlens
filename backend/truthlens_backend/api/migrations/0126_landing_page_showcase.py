from django.db import migrations, models


SHOWCASE_DEFAULT = {
    "enabled": False,
    "label": "SEE TRUTHLENS IN ACTION",
    "title": "Investigate without leaving the page.",
    "description": "Use the TruthLens browser extension to examine questionable content, review supporting evidence, and make more informed decisions.",
    "primary_cta": "Explore how it works",
    "image_position": "LEFT",
}


def upgrade_draft(apps, schema_editor):
    State = apps.get_model("api", "LandingPageState")
    for state in State.objects.using(schema_editor.connection.alias).filter(schema_version=1):
        state.draft_content = {**state.draft_content, "showcase": dict(SHOWCASE_DEFAULT)}
        state.schema_version = 2
        state.save(update_fields=["draft_content", "schema_version"])


class Migration(migrations.Migration):
    dependencies = [("api", "0125_landing_page_media")]

    operations = [
        migrations.AlterField(model_name="landingpagestate", name="schema_version", field=models.PositiveSmallIntegerField(default=2)),
        migrations.AlterField(model_name="landingpagerevision", name="schema_version", field=models.PositiveSmallIntegerField(default=2)),
        migrations.RunPython(upgrade_draft),
    ]
