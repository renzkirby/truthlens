from django.conf import settings
from django.db import migrations, models
from django.db.models import Q
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0118_organization_post_foundation"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(model_name="organizationpost", name="image_object_key", field=models.CharField(max_length=255, blank=True, default="", editable=False)),
        migrations.AddField(model_name="organizationpost", name="image_alt", field=models.CharField(max_length=500, blank=True, default="")),
        migrations.AddField(model_name="organizationpost", name="image_credit", field=models.CharField(max_length=255, blank=True, default="")),
        migrations.AddField(model_name="organizationpost", name="image_rights_confirmed_at", field=models.DateTimeField(null=True, blank=True)),
        migrations.AddField(model_name="organizationpost", name="image_rights_confirmed_by", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="organizationpost", name="edited_after_publication_at", field=models.DateTimeField(null=True, blank=True)),
        migrations.AddConstraint(model_name="organizationpost", constraint=models.CheckConstraint(condition=(Q(image_object_key="", image_alt="", image_credit="", image_rights_confirmed_at__isnull=True, image_rights_confirmed_by__isnull=True) | (~Q(image_object_key="") & ~Q(image_alt="") & Q(image_rights_confirmed_at__isnull=False))), name="org_post_image_shape_ck")),
    ]
