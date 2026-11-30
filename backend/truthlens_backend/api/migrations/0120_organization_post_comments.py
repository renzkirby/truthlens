from django.conf import settings
from django.db import migrations, models
from django.db.models import Q
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0119_organization_post_media"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="OrganizationPostComment",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("post", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="comments", to="api.organizationpost")),
                ("commenter", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="organization_post_comments", to=settings.AUTH_USER_MODEL)),
                ("parent", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="replies", to="api.organizationpostcomment")),
                ("comment_text", models.TextField(editable=False)),
                ("comment_rich", models.JSONField()),
                ("commented_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("edited_at", models.DateTimeField(null=True, blank=True)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("withdrawn_at", models.DateTimeField(null=True, blank=True)),
                ("safety_removed_at", models.DateTimeField(null=True, blank=True)),
                ("safety_removed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(condition=~Q(comment_text=""), name="org_post_comment_nonempty_ck"),
                    models.CheckConstraint(condition=Q(revision__gte=1), name="org_post_comment_revision_ck"),
                    models.CheckConstraint(condition=Q(parent__isnull=True) | ~Q(parent=models.F("id")), name="org_post_comment_no_self_ck"),
                ],
                "indexes": [
                    models.Index(fields=["post", "commented_at", "id"], name="org_post_comment_order_idx"),
                ],
            },
        ),
    ]
