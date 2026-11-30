"""Partner publishing HTTP boundary with shared error and cache handling."""
from collections.abc import Mapping
from functools import wraps

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Count, IntegerField, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes, throttle_classes, parser_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .models import CommunityReport, OrganizationPost, OrganizationPostComment
from .community_access_permissions import CommunityContributionRestrictedError, community_contribution_restriction_payload
from .organization_public_presence_service import get_public_partner_by_slug, is_public_partner_eligible
from .organization_service import PartnerCapability
from .organization_post_service import (
    _lock_scope, OrganizationPostAuthorizationError, OrganizationPostConflict,
    create_draft, update_draft, publish_draft, discard_draft, edit_publication,
    withdraw_publication, public_organization_posts,
)
from .organization_post_comment_service import (
    create_post_comment, edit_post_comment, withdraw_post_comment,
    public_comment_rows, project_public_comment,
)
from .organization_post_safety_service import report_partner_content
from .organization_post_media_service import (
    OrganizationPostMediaError, replace_post_image, remove_post_image,
    read_public_post_image, read_draft_post_image, read_safety_post_image,
)
from .platform_identity_service import platform_staff_identity_q, can_participate_in_community
from .throttles import PublicPartnerRateThrottle, TruthLensUserRateThrottle, CommunityReportBurstRateThrottle, CommunityReportHourlyRateThrottle


def no_store_response(view):
    """Apply privacy headers to successful and DRF-generated error responses."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    return wrapped


def publishing_api(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        try:
            response = view(request, *args, **kwargs)
        except OrganizationPostAuthorizationError as error:
            raise PermissionDenied(str(error)) from error
        except CommunityContributionRestrictedError as error:
            return Response(error.payload, status=403, headers={"Cache-Control": "private, no-store"})
        except OrganizationPostConflict as error:
            response = Response({"detail": str(error)}, status=409)
        except OrganizationPostMediaError:
            response = Response({"detail": "Image storage is temporarily unavailable."}, status=503)
        except DjangoValidationError as error:
            raise ValidationError(error.message_dict if hasattr(error, "message_dict") else error.messages) from error
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    return wrapped


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, Mapping):
            return super().to_internal_value(data)
        unknown = set(data) - set(self.fields)
        if unknown:
            raise ValidationError({field: "This field is not supported." for field in sorted(unknown)})
        return super().to_internal_value(data)


class ContentInput(StrictSerializer):
    category = serializers.ChoiceField(choices=OrganizationPost.Category.choices, allow_blank=True, required=False)
    title = serializers.CharField(max_length=255, allow_blank=True, required=False)
    body_rich = serializers.JSONField(allow_null=True, required=False)
    byline = serializers.CharField(max_length=255, allow_blank=True, required=False)
    article_origin = serializers.ChoiceField(choices=OrganizationPost.ArticleOrigin.choices, allow_blank=True, required=False)
    republication_mode = serializers.ChoiceField(choices=OrganizationPost.RepublicationMode.choices, allow_blank=True, required=False)
    original_source_url = serializers.CharField(max_length=2000, allow_blank=True, required=False)
    original_published_at = serializers.DateField(allow_null=True, required=False)


class DraftInput(ContentInput):
    content_type = serializers.ChoiceField(choices=OrganizationPost.ContentType.choices)


class RevisionInput(StrictSerializer):
    expected_revision = serializers.IntegerField(min_value=1)


class EditInput(ContentInput):
    expected_revision = serializers.IntegerField(min_value=1)
    rights_confirmed = serializers.BooleanField(required=False, default=False)


class PublishInput(RevisionInput):
    rights_confirmed = serializers.BooleanField(required=False, default=False)


class ImageInput(RevisionInput):
    image = serializers.FileField(max_length=255)
    alt = serializers.CharField(max_length=500, allow_blank=True, required=False, default="")
    credit = serializers.CharField(max_length=255, allow_blank=True, required=False, default="")
    rights_confirmed = serializers.BooleanField()


class CommentInput(StrictSerializer):
    comment_rich = serializers.JSONField()
    parent_id = serializers.UUIDField(required=False, allow_null=True)


class CommentEditInput(RevisionInput):
    comment_rich = serializers.JSONField()


class ReportInput(StrictSerializer):
    reason = serializers.ChoiceField(choices=[(value, label) for value, label in CommunityReport.Reason.choices if value != CommunityReport.Reason.INAPPROPRIATE])
    notes = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")
    comment_id = serializers.UUIDField(required=False, allow_null=True)


def validated(cls, request):
    serializer = cls(data=request.data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def public_posts_with_counts():
    # Correlated count on the post FK avoids grouping the entire joined
    # publication/comment stream before the ordered page can be selected.
    counts = (
        OrganizationPostComment.objects.filter(
            post_id=OuterRef("pk"), commenter__isnull=False,
            withdrawn_at__isnull=True, safety_removed_at__isnull=True,
        )
        .exclude(platform_staff_identity_q("commenter"))
        .order_by().values("post_id").annotate(total=Count("pk")).values("total")
    )
    return public_organization_posts().select_related("organization").annotate(
        comment_count=Coalesce(Subquery(counts, output_field=IntegerField()), 0),
    )


def project_post(post, *, detail=False, management=False, actor=None, capabilities=()):
    organization = post.organization
    base = {
        "id": str(post.pk),
        "organization": {
            "id": str(organization.pk), "slug": organization.slug, "name": organization.name,
            "logo_url": organization.logo_url if organization.public_logo_enabled else None,
        },
        "content_type": post.content_type, "category": post.category, "title": post.title,
        "preview": post.body[:600], "byline": post.byline,
        "published_at": post.published_at, "edited_at": post.edited_after_publication_at,
        "article_origin": post.article_origin, "republication_mode": post.republication_mode,
        "original_source_url": post.original_source_url, "original_published_at": post.original_published_at,
        "has_image": bool(post.image_object_key), "image_alt": post.image_alt, "image_credit": post.image_credit,
        "comment_count": getattr(post, "comment_count", 0),
        "can_report": bool(can_participate_in_community(actor) and post.published_by_id != actor.pk),
    }
    if detail or management:
        base.update(body=post.body, body_rich=post.body_rich)
    if management:
        admin = PartnerCapability.MANAGE_ORGANIZATION_POSTS in capabilities
        draft = post.published_at is None
        manager = admin or post.published_by_id == actor.pk
        from .organization_post_safety_service import ensure_partner_target_editable
        editable = not post.withdrawn_at and not post.safety_removed_at and (draft or manager)
        if editable and not draft:
            try:
                ensure_partner_target_editable(post=post)
            except OrganizationPostConflict:
                editable = False
        contribution = community_contribution_restriction_payload(actor) is None
        base.update(
            revision=post.revision, updated_at=post.updated_at,
            state="DRAFT" if draft else "WITHDRAWN" if post.withdrawn_at else "REMOVED" if post.safety_removed_at else "PUBLISHED",
            created_by=post.created_by.username if post.created_by_id else None,
            updated_by=post.updated_by.username if post.updated_by_id else None,
            published_by=post.published_by.username if post.published_by_id else None,
            can_edit=bool(editable and contribution and (draft or is_public_partner_eligible(organization))),
            can_publish=bool(draft and contribution and is_public_partner_eligible(organization)),
            can_remove=bool((draft and (admin or post.created_by_id == actor.pk)) or (not draft and not post.withdrawn_at and manager)),
        )
    return base


def _managed_posts(organization):
    return OrganizationPost.objects.filter(organization=organization).select_related(
        "organization", "created_by", "updated_by", "published_by",
    )


def _page(request, queryset, project, *, max_limit=50, default=20):
    class PageInput(serializers.Serializer):
        limit = serializers.IntegerField(min_value=1, max_value=max_limit, default=default)
        offset = serializers.IntegerField(min_value=0, max_value=100000, default=0)
    s = PageInput(data=request.query_params)
    s.is_valid(raise_exception=True)
    limit, offset = s.validated_data["limit"], s.validated_data["offset"]
    rows = list(queryset[offset:offset + limit + 1])
    return Response({"results": [project(row) for row in rows[:limit]], "next_offset": offset + limit if len(rows) > limit else None})


@no_store_response
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
@publishing_api
def manage_posts(request, organization_id):
    with transaction.atomic():
        organization, actor, capabilities = _lock_scope(organization_id=organization_id, actor=request.user, contribution=False)
        if request.method == "POST":
            data = validated(DraftInput, request)
            post = create_draft(organization_id=organization_id, actor=actor, content_type=data.pop("content_type"), changes=data)
            return Response(project_post(post, management=True, actor=actor, capabilities=capabilities), status=201)
        state = request.query_params.get("state", "drafts")
        if state not in {"drafts", "published", "withdrawn", "removed"}:
            raise ValidationError({"state": "Select a valid publication state."})
        qs = _managed_posts(organization)
        if state == "drafts":
            qs = qs.filter(published_at__isnull=True).order_by("-updated_at", "-id")
        elif state == "withdrawn":
            qs = qs.filter(withdrawn_at__isnull=False).order_by("-published_at", "-id")
        elif state == "removed":
            qs = qs.filter(withdrawn_at__isnull=True, safety_removed_at__isnull=False).order_by("-published_at", "-id")
        else:
            qs = qs.filter(published_at__isnull=False, withdrawn_at__isnull=True, safety_removed_at__isnull=True).order_by("-published_at", "-id")
        response = _page(request, qs, lambda post: project_post(post, management=True, actor=actor, capabilities=capabilities))
        response.data["organization"] = {"id": str(organization.pk), "name": organization.name, "slug": organization.slug}
        response.data["can_create"] = community_contribution_restriction_payload(actor) is None
        response.data["public_profile_available"] = is_public_partner_eligible(organization)
        return response


@no_store_response
@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
@publishing_api
def manage_post(request, organization_id, post_id):
    with transaction.atomic():
        organization, actor, capabilities = _lock_scope(organization_id=organization_id, actor=request.user, contribution=False)
        post = get_object_or_404(_managed_posts(organization), pk=post_id)
        draft = post.published_at is None
        scope = {"organization_id": organization_id, "post_id": post_id, "actor": actor}
        if request.method == "PATCH":
            data = validated(EditInput, request)
            revision, rights = data.pop("expected_revision"), data.pop("rights_confirmed")
            if draft:
                post = update_draft(**scope, expected_revision=revision, changes=data)
            else:
                post = edit_publication(**scope, expected_revision=revision, changes=data, rights_confirmed=rights)
        elif request.method == "DELETE":
            data = validated(RevisionInput, request)
            if draft:
                discard_draft(**scope, **data)
            else:
                withdraw_publication(**scope, **data)
            return Response(status=204)
        return Response(project_post(post, management=True, actor=actor, capabilities=capabilities))


@no_store_response
@api_view(["POST"])
@permission_classes([IsAuthenticated])
@publishing_api
def publish_post(request, organization_id, post_id):
    data = validated(PublishInput, request)
    post = publish_draft(organization_id=organization_id, post_id=post_id, actor=request.user, **data)
    return Response(project_post(post, detail=True, actor=request.user))


@no_store_response
@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([PublicPartnerRateThrottle])
@publishing_api
def partner_posts(request, slug):
    org = get_public_partner_by_slug(slug)
    if org is None:
        raise NotFound()
    qs = public_posts_with_counts().filter(organization=org)
    kind = request.query_params.get("content_type")
    if kind:
        if kind not in OrganizationPost.ContentType.values:
            raise ValidationError({"content_type": "Choose Post or Article."})
        qs = qs.filter(content_type=kind)
    return _page(request, qs.order_by("-published_at", "-id"), lambda post: project_post(post, actor=request.user))


@no_store_response
@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([PublicPartnerRateThrottle])
@publishing_api
def post_detail(request, post_id):
    post = get_object_or_404(public_posts_with_counts(), pk=post_id)
    return Response(project_post(post, detail=True, actor=request.user))


def _image_response(data):
    return HttpResponse(data, content_type="image/png")


@no_store_response
@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([PublicPartnerRateThrottle])
@publishing_api
def public_image(request, post_id):
    post = get_object_or_404(public_organization_posts().only("organization_id"), pk=post_id)
    try:
        return _image_response(read_public_post_image(organization_id=post.organization_id, post_id=post_id))
    except OrganizationPostConflict as error:
        raise NotFound() from error


@no_store_response
@api_view(["GET", "PUT", "DELETE"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
@publishing_api
def manage_image(request, organization_id, post_id):
    scope = {"organization_id": organization_id, "post_id": post_id, "actor": request.user}
    if request.method == "GET":
        return _image_response(read_draft_post_image(**scope))
    if request.method == "PUT":
        # The service owns the durable commit boundary; do not wrap it in another atomic block.
        data = validated(ImageInput, request)
        post = replace_post_image(**scope, uploaded_file=data.pop("image"), **data)
    else:
        data = validated(RevisionInput, request)
        post = remove_post_image(**scope, **data)
    return Response({"id": str(post.pk), "revision": post.revision, "has_image": bool(post.image_object_key), "image_alt": post.image_alt, "image_credit": post.image_credit})


@no_store_response
@api_view(["GET"])
@permission_classes([IsAuthenticated])
@publishing_api
def safety_image(request, case_id):
    return _image_response(read_safety_post_image(case_id=case_id, actor=request.user))


def comment_payload(comment, actor):
    data = project_public_comment(comment)
    if not data["unavailable"] and can_participate_in_community(actor) and comment.commenter_id == actor.pk:
        data["revision"] = comment.revision
        data["can_withdraw"] = True
        from .organization_post_safety_service import ensure_partner_target_editable
        try:
            ensure_partner_target_editable(post=comment.post, comment=comment)
            data["can_edit"] = community_contribution_restriction_payload(actor) is None
        except OrganizationPostConflict:
            data["can_edit"] = False
    return data


@no_store_response
@api_view(["GET", "POST"])
@permission_classes([AllowAny])
@throttle_classes([PublicPartnerRateThrottle])
@publishing_api
def post_comments(request, post_id):
    post = get_object_or_404(public_organization_posts(), pk=post_id)
    if request.method == "GET":
        return _page(request, public_comment_rows(organization_id=post.organization_id, post_id=post.pk), lambda row: comment_payload(row, request.user))
    if not request.user.is_authenticated:
        raise PermissionDenied("Sign in to comment.")
    comment = create_post_comment(organization_id=post.organization_id, post_id=post_id, actor=request.user, **validated(CommentInput, request))
    return Response(comment_payload(comment, request.user), status=201)


@no_store_response
@api_view(["PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
@publishing_api
def post_comment(request, post_id, comment_id):
    # For withdrawal only, allow the author to remove their own comment even
    # after the containing publication becomes hidden; no private content is returned.
    qs = OrganizationPostComment.objects.filter(post_id=post_id, commenter=request.user)
    if request.method == "PATCH":
        qs = qs.filter(post__in=public_organization_posts())
    row = get_object_or_404(qs.select_related("post"), pk=comment_id)
    scope = {"organization_id": row.post.organization_id, "post_id": post_id, "comment_id": comment_id, "actor": request.user}
    if request.method == "DELETE":
        withdraw_post_comment(**scope, **validated(RevisionInput, request))
        return Response(status=204)
    comment = edit_post_comment(**scope, **validated(CommentEditInput, request))
    return Response(comment_payload(comment, request.user))


@no_store_response
@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([TruthLensUserRateThrottle, CommunityReportBurstRateThrottle, CommunityReportHourlyRateThrottle])
@publishing_api
def post_report(request, post_id):
    post = get_object_or_404(public_organization_posts(), pk=post_id)
    report, _ = report_partner_content(organization_id=post.organization_id, post_id=post_id, actor=request.user, **validated(ReportInput, request))
    return Response({"id": str(report.pk), "detail": "Your report has been submitted to Platform Safety."}, status=201)
