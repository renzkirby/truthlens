from django.conf import settings
from django.db import migrations, models
from django.db.models import Q
import django.core.validators
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0117_legal_policy_preview_acceptance"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="OrganizationPost",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("organization", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="community_posts", to="api.organization")),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("updated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("published_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("withdrawn_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("safety_removed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("rights_confirmed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("content_type", models.CharField(max_length=16, choices=[("POST", "Post"), ("ARTICLE", "Article")])),
                ("category", models.CharField(max_length=24, choices=[("GENERAL", "General"), ("MEDIA_LITERACY", "Media literacy"), ("ANNOUNCEMENT", "Announcement"), ("ADVISORY", "Advisory"), ("WARNING", "Warning"), ("EVENT", "Event")], blank=True, default="")),
                ("title", models.CharField(max_length=255, blank=True, default="")),
                ("body", models.TextField(blank=True, default="", editable=False)),
                ("body_rich", models.JSONField(null=True, blank=True)),
                ("byline", models.CharField(max_length=255, blank=True, default="")),
                ("article_origin", models.CharField(max_length=16, choices=[("ORIGINAL", "Original"), ("REPUBLISHED", "Previously published")], blank=True, default="")),
                ("republication_mode", models.CharField(max_length=16, choices=[("FULL", "Full article"), ("EXCERPT", "Excerpt or summary")], blank=True, default="")),
                ("original_source_url", models.URLField(max_length=2000, blank=True, default="", validators=[django.core.validators.URLValidator(schemes=["http", "https"])])),
                ("original_published_at", models.DateField(null=True, blank=True)),
                ("rights_confirmed_at", models.DateTimeField(null=True, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("published_at", models.DateTimeField(null=True, blank=True)),
                ("withdrawn_at", models.DateTimeField(null=True, blank=True)),
                ("safety_removed_at", models.DateTimeField(null=True, blank=True)),
                ("revision", models.PositiveIntegerField(default=1)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(condition=Q(content_type__in=["POST", "ARTICLE"]), name="org_post_content_type_ck"),
                    models.CheckConstraint(condition=Q(published_at__isnull=False) | Q(withdrawn_at__isnull=True, safety_removed_at__isnull=True), name="org_post_draft_state_ck"),
                    models.CheckConstraint(condition=Q(published_at__isnull=True) | (Q(content_type="POST") & ~Q(body="")) | (Q(content_type="ARTICLE") & ~Q(body="") & ~Q(title="") & Q(article_origin__in=["ORIGINAL", "REPUBLISHED"])), name="org_post_published_shape_ck"),
                    models.CheckConstraint(condition=Q(content_type="ARTICLE") | Q(article_origin="", republication_mode="", original_source_url="", original_published_at__isnull=True, rights_confirmed_at__isnull=True, rights_confirmed_by__isnull=True, byline="", title=""), name="org_post_article_fields_ck"),
                    models.CheckConstraint(condition=~Q(article_origin="REPUBLISHED") | Q(published_at__isnull=True) | (~Q(original_source_url="") & Q(republication_mode__in=["FULL", "EXCERPT"], rights_confirmed_at__isnull=False)), name="org_post_republication_ck"),
                    models.CheckConstraint(condition=Q(article_origin="REPUBLISHED") | Q(republication_mode="", original_source_url="", original_published_at__isnull=True, rights_confirmed_at__isnull=True, rights_confirmed_by__isnull=True), name="org_post_source_fields_ck"),
                    models.CheckConstraint(condition=Q(revision__gte=1), name="org_post_revision_ck"),
                ],
                "indexes": [
                    models.Index(fields=["organization", "-published_at", "-id"], name="org_post_org_published_idx"),
                    models.Index(fields=["-published_at", "-id"], condition=Q(published_at__isnull=False, withdrawn_at__isnull=True, safety_removed_at__isnull=True), name="org_post_public_order_idx"),
                    models.Index(fields=["organization", "-updated_at", "-id"], condition=Q(published_at__isnull=True), name="org_post_org_drafts_idx"),
                ],
            },
        ),
    ]
