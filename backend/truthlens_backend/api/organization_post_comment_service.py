"""Internal personal commenting foundation for Partner posts and articles.

No public API is wired yet. Comments are retained when withdrawn so that
moderation and reply history can remain coherent. Safety case guards must be
connected before the public mutation routes are enabled.
"""
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .community_access_permissions import ensure_can_start_community_contribution
from .models import Organization, OrganizationPost, OrganizationPostComment
from .organization_post_service import (
    OrganizationPostAuthorizationError, OrganizationPostConflict,
    public_organization_posts,
)
from .organization_public_presence_service import is_public_partner_eligible
from .platform_identity_service import can_participate_in_community, is_platform_staff_identity
from .rich_text_schema import PROFILE_COMMENT, RichTextSchemaError, normalize_rich_text_with_plain


def _lock_context(*, organization_id, post_id, actor, contribution=True, require_visible=True):
    if not actor or not actor.is_authenticated or not actor.pk:
        raise OrganizationPostAuthorizationError("Sign in to participate in Community.")
    organization = Organization.objects.select_for_update().filter(pk=organization_id).first()
    if organization is None:
        raise OrganizationPostConflict("Publication is unavailable.")
    current_actor = User.objects.select_for_update().filter(pk=actor.pk).first()
    if not can_participate_in_community(current_actor):
        raise OrganizationPostAuthorizationError("This account cannot participate in Community.")
    if contribution:
        ensure_can_start_community_contribution(current_actor)
    post = OrganizationPost.objects.select_for_update().filter(
        pk=post_id, organization=organization, published_at__isnull=False,
    ).first()
    if post is None or (require_visible and (
        not is_public_partner_eligible(organization) or post.withdrawn_at is not None
        or post.safety_removed_at is not None
    )):
        raise OrganizationPostConflict("Publication is unavailable.")
    return post, current_actor


def _validated_content(value):
    try:
        rich, plain = normalize_rich_text_with_plain(value, profile=PROFILE_COMMENT)
    except RichTextSchemaError as error:
        raise ValidationError({"comment_rich": str(error)}) from error
    if not plain.strip():
        raise ValidationError({"comment_rich": "Enter a comment."})
    return rich, plain


def _visible_comment(comment):
    # Account deletion or conversion into a platform staff identity must not
    # expose a personal comment through the public projection.
    return bool(
        comment.commenter_id is not None
        and comment.withdrawn_at is None
        and comment.safety_removed_at is None
        and not is_platform_staff_identity(comment.commenter)
    )


def _owned_comment(*, post, comment_id, actor, expected_revision):
    comment = OrganizationPostComment.objects.select_for_update().filter(
        pk=comment_id, post=post,
    ).first()
    if comment is None or comment.withdrawn_at is not None:
        raise OrganizationPostConflict("Comment is unavailable.")
    if comment.commenter_id != actor.pk:
        raise OrganizationPostAuthorizationError("You can only manage your own comments.")
    if type(expected_revision) is not int or expected_revision != comment.revision:
        raise OrganizationPostConflict("This comment has changed. Reload it before continuing.")
    return comment


def _ensure_comment_editable(comment):
    if comment.safety_removed_at is not None:
        raise OrganizationPostConflict("A removed comment cannot be edited.")
    from .organization_post_safety_service import ensure_partner_target_editable
    ensure_partner_target_editable(post=comment.post, comment=comment)


@transaction.atomic
def create_post_comment(*, organization_id, post_id, actor, comment_rich, parent_id=None):
    post, actor = _lock_context(organization_id=organization_id, post_id=post_id, actor=actor)
    parent = None
    if parent_id is not None:
        parent = OrganizationPostComment.objects.select_for_update().filter(
            pk=parent_id, post=post,
        ).first()
        if parent is None or not _visible_comment(parent):
            raise OrganizationPostConflict("The comment you are replying to is unavailable.")
        if parent.parent_id is not None:
            raise ValidationError({"parent_id": "Reply to the original comment instead."})
    rich, plain = _validated_content(comment_rich)
    comment = OrganizationPostComment(
        post=post, commenter=actor, parent=parent,
        comment_rich=rich, comment_text=plain,
    )
    comment.full_clean()
    comment.save()
    return comment


@transaction.atomic
def edit_post_comment(*, organization_id, post_id, comment_id, actor, expected_revision, comment_rich):
    post, actor = _lock_context(organization_id=organization_id, post_id=post_id, actor=actor)
    comment = _owned_comment(post=post, comment_id=comment_id, actor=actor, expected_revision=expected_revision)
    _ensure_comment_editable(comment)
    comment.comment_rich, comment.comment_text = _validated_content(comment_rich)
    comment.edited_at = timezone.now()
    comment.revision += 1
    comment.full_clean()
    comment.save()
    return comment


@transaction.atomic
def withdraw_post_comment(*, organization_id, post_id, comment_id, actor, expected_revision):
    # Withdrawal remains available to a restricted personal account, even if
    # the publication is no longer publicly visible. The record is retained.
    post, actor = _lock_context(
        organization_id=organization_id, post_id=post_id, actor=actor,
        contribution=False, require_visible=False,
    )
    comment = _owned_comment(post=post, comment_id=comment_id, actor=actor, expected_revision=expected_revision)
    comment.withdrawn_at = timezone.now()
    comment.revision += 1
    comment.save(update_fields=["withdrawn_at", "revision", "updated_at"])
    return comment


def public_comment_rows(*, organization_id, post_id):
    """Internal read queryset; never serialize raw removed or withdrawn rows."""
    eligible = public_organization_posts().filter(organization_id=organization_id, pk=post_id)
    return OrganizationPostComment.objects.filter(post__in=eligible).select_related(
        "commenter", "commenter__profile",
    ).order_by("commented_at", "id")


def project_public_comment(comment):
    """Return only privacy-safe public fields, including reply tombstones.

    The caller must obtain the row through the current eligible-publication
    queryset. Future API code must use this projection or an equivalent
    allowlisted serializer; it must not serialize raw model rows.
    """
    visible = _visible_comment(comment)
    return {
        "id": str(comment.pk),
        "post_id": str(comment.post_id),
        "parent_id": str(comment.parent_id) if comment.parent_id else None,
        "commenter": {"username": comment.commenter.username} if visible else None,
        "comment_text": comment.comment_text if visible else "",
        "comment_rich": comment.comment_rich if visible else None,
        "commented_at": comment.commented_at,
        "edited_at": comment.edited_at if visible else None,
        "unavailable": not visible,
    }
