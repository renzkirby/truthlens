from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("api", "0122_partner_safety_notices")]

    operations = [
        migrations.RemoveConstraint(model_name="organizationpost", name="org_post_image_shape_ck"),
        migrations.AddConstraint(
            model_name="organizationpost",
            constraint=models.CheckConstraint(
                condition=(
                    Q(image_object_key="", image_alt="", image_credit="", image_rights_confirmed_at__isnull=True, image_rights_confirmed_by__isnull=True)
                    | (~Q(image_object_key="") & Q(image_rights_confirmed_at__isnull=False))
                ),
                name="org_post_image_shape_ck",
            ),
        ),
    ]
