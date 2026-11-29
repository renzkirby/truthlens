"""Private institutional publishing foundation.

Public routes, media and moderation are intentionally not wired until the
remaining release gates are implemented and tested.
"""
from urllib.parse import urlsplit

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .community_access_permissions import ensure_can_start_community_contribution
from .organization_post_audit_service import record_partner_post_action
from .models import Organization, OrganizationMembership, OrganizationPost
from .organization_public_presence_service import PUBLIC_PARTNER_ELIGIBILITY, is_public_partner_eligible
from .organization_service import PartnerCapability, get_membership_capabilities
from .platform_identity_service import can_participate_in_community
from .rich_text_schema import (
    PROFILE_DISCUSSION, PROFILE_PUBLICATION, RichTextSchemaError,
    normalize_rich_text_with_plain,
)


class OrganizationPostAuthorizationError(PermissionError):
    pass


class OrganizationPostConflict(ValueError):
    pass


EDITABLE_FIELDS = frozenset({
    "category", "title", "body_rich", "byline", "article_origin",
    "republication_mode", "original_source_url", "original_published_at",
})


def public_organization_posts():
    """One authoritative queryset for future public lists and detail reads."""
    return OrganizationPost.objects.filter(
        published_at__isnull=False,
        withdrawn_at__isnull=True,
        safety_removed_at__isnull=True,
        **{f"organization__{key}": value for key, value in PUBLIC_PARTNER_ELIGIBILITY.items()},
    )


def _lock_scope(*, organization_id, actor, require_public=False, contribution=True):
    if not actor or not actor.is_authenticated or not actor.pk:
        raise OrganizationPostAuthorizationError("Sign in to manage partner posts.")
    # Serialize organization lifecycle and membership mutations with publishing.
    organization = Organization.objects.select_for_update().filter(pk=organization_id).first()
    if organization is None:
        raise OrganizationPostAuthorizationError("Organization is unavailable.")
    current_actor = User.objects.select_for_update().filter(pk=actor.pk).first()
    if not can_participate_in_community(current_actor):
        raise OrganizationPostAuthorizationError("This account cannot manage partner posts.")
    membership = OrganizationMembership.objects.select_for_update().filter(
        organization=organization, user=current_actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise OrganizationPostAuthorizationError("An active organization membership is required.")
    membership.organization = organization
    capabilities = get_membership_capabilities(membership)
    if PartnerCapability.PUBLISH_ORGANIZATION_POST not in capabilities:
        raise OrganizationPostAuthorizationError("You cannot publish for this organization.")
    if contribution:
        ensure_can_start_community_contribution(current_actor)
    if require_public and not is_public_partner_eligible(organization):
        raise OrganizationPostAuthorizationError("Enable the organization's public profile before publishing.")
    return organization, current_actor, capabilities


def _locked_draft(organization, post_id, expected_revision):
    post = OrganizationPost.objects.select_for_update().filter(
        organization=organization, pk=post_id, published_at__isnull=True,
    ).first()
    if post is None:
        raise OrganizationPostConflict("Draft is unavailable.")
    if type(expected_revision) is not int or post.revision != expected_revision:
        raise OrganizationPostConflict("This draft has changed. Reload it before continuing.")
    return post


def _validate_content(post, *, publishing=False, rights_confirmed=False):
    profile = PROFILE_PUBLICATION if post.content_type == OrganizationPost.ContentType.ARTICLE else PROFILE_DISCUSSION
    if post.body_rich is None:
        post.body = ""
    else:
        try:
            post.body_rich, post.body = normalize_rich_text_with_plain(post.body_rich, profile=profile)
        except RichTextSchemaError as error:
            raise ValidationError({"body_rich": str(error)}) from error
    for field in ("title", "byline", "original_source_url"):
        value = getattr(post, field)
        if not isinstance(value, str):
            raise ValidationError({field: "Enter text."})
        setattr(post, field, value.strip())
    if post.original_source_url:
        try:
            url = urlsplit(post.original_source_url)
            if url.scheme.lower() not in {"http", "https"} or not url.hostname or url.username is not None or url.password is not None:
                raise ValueError("Unsupported URL.")
        except ValueError as error:
            raise ValidationError({"original_source_url": "Enter a valid HTTP or HTTPS article URL without credentials."}) from error
    if publishing:
        if not post.body.strip():
            raise ValidationError({"body_rich": "Enter content before publishing."})
        if post.content_type == OrganizationPost.ContentType.ARTICLE:
            if not post.title:
                raise ValidationError({"title": "Enter an article title."})
            if not post.article_origin:
                raise ValidationError({"article_origin": "Choose the article origin."})
            if post.article_origin == OrganizationPost.ArticleOrigin.REPUBLISHED:
                if not post.original_source_url:
                    raise ValidationError({"original_source_url": "Enter the original article URL."})
                if not post.republication_mode:
                    raise ValidationError({"republication_mode": "Choose full article or excerpt."})
                if rights_confirmed is not True:
                    raise ValidationError({"rights_confirmed": "Confirm permission to republish this content."})
    post.full_clean()


def _apply_changes(post, changes):
    if set(changes) - EDITABLE_FIELDS:
        raise ValidationError("Unsupported content fields.")
    for name, value in changes.items():
        setattr(post, name, value)
    # Clearing republication metadata when the user chooses an original article
    # avoids retaining hidden source fields. All other incompatible fields fail.
    if post.article_origin != OrganizationPost.ArticleOrigin.REPUBLISHED:
        post.original_source_url = ""
        post.original_published_at = None
        post.republication_mode = ""


@transaction.atomic
def create_draft(*, organization_id, actor, content_type, changes):
    organization, actor, _ = _lock_scope(organization_id=organization_id, actor=actor)
    post = OrganizationPost(
        organization=organization, created_by=actor, updated_by=actor,
        content_type=content_type,
        article_origin=OrganizationPost.ArticleOrigin.ORIGINAL if content_type == OrganizationPost.ContentType.ARTICLE else "",
    )
    _apply_changes(post, changes)
    _validate_content(post)
    post.save()
    record_partner_post_action(post=post, actor=actor, action="DRAFT_CREATED")
    return post


@transaction.atomic
def update_draft(*, organization_id, post_id, actor, expected_revision, changes):
    organization, actor, _ = _lock_scope(organization_id=organization_id, actor=actor)
    post = _locked_draft(organization, post_id, expected_revision)
    _apply_changes(post, changes)
    post.updated_by = actor
    post.revision += 1
    _validate_content(post)
    post.save()
    record_partner_post_action(post=post, actor=actor, action="DRAFT_SAVED")
    return post


@transaction.atomic
def publish_draft(*, organization_id, post_id, actor, expected_revision, rights_confirmed=False):
    """Internal transition only; no publicly reachable route in this checkpoint."""
    organization, actor, _ = _lock_scope(
        organization_id=organization_id, actor=actor, require_public=True,
    )
    post = _locked_draft(organization, post_id, expected_revision)
    post.published_at = timezone.now()
    post.published_by = actor
    post.updated_by = actor
    post.revision += 1
    if post.article_origin == OrganizationPost.ArticleOrigin.REPUBLISHED and rights_confirmed is True:
        post.rights_confirmed_at = post.published_at
        post.rights_confirmed_by = actor
    _validate_content(post, publishing=True, rights_confirmed=rights_confirmed)
    post.save()
    record_partner_post_action(post=post, actor=actor, action="PUBLISHED")
    return post


@transaction.atomic
def discard_draft(*, organization_id, post_id, actor, expected_revision):
    organization, actor, capabilities = _lock_scope(
        organization_id=organization_id, actor=actor, contribution=False,
    )
    post = _locked_draft(organization, post_id, expected_revision)
    if post.created_by_id != actor.pk and PartnerCapability.MANAGE_ORGANIZATION_POSTS not in capabilities:
        raise OrganizationPostAuthorizationError("Only the creator or an organization administrator can delete this draft.")
    from .organization_post_media_service import _valid_key, schedule_image_cleanup
    image_key = post.image_object_key
    owns_image = bool(image_key and _valid_key(post, image_key))
    record_partner_post_action(post=post, actor=actor, action="DRAFT_DISCARDED")
    post.delete()
    if owns_image:
        schedule_image_cleanup(image_key)


def _locked_published(organization, post_id, expected_revision):
    post = OrganizationPost.objects.select_for_update().filter(
        organization=organization, pk=post_id, published_at__isnull=False,
        withdrawn_at__isnull=True,
    ).first()
    if post is None:
        raise OrganizationPostConflict("Publication is unavailable.")
    if type(expected_revision) is not int or post.revision != expected_revision:
        raise OrganizationPostConflict("This publication has changed. Reload it before continuing.")
    return post


def _require_publication_manager(post, actor, capabilities):
    # The member who actually published a shared draft owns ordinary management
    # authority. The original draft creator does not acquire it automatically.
    if post.published_by_id != actor.pk and PartnerCapability.MANAGE_ORGANIZATION_POSTS not in capabilities:
        raise OrganizationPostAuthorizationError("Only the publisher or an organization administrator can manage this publication.")


def _ensure_publication_editable(post):
    if post.safety_removed_at is not None:
        raise OrganizationPostConflict("A removed publication cannot be edited.")
    from .organization_post_safety_service import ensure_partner_target_editable
    ensure_partner_target_editable(post=post)


@transaction.atomic
def edit_publication(*, organization_id, post_id, actor, expected_revision, changes, rights_confirmed=False):
    """Internal operation; public mutations are not wired in this checkpoint."""
    organization, actor, capabilities = _lock_scope(
        organization_id=organization_id, actor=actor, require_public=True,
    )
    post = _locked_published(organization, post_id, expected_revision)
    _require_publication_manager(post, actor, capabilities)
    _ensure_publication_editable(post)
    _apply_changes(post, changes)
    now = timezone.now()
    if post.article_origin == OrganizationPost.ArticleOrigin.REPUBLISHED:
        # A material edit requires a fresh confirmation covering the new text.
        if rights_confirmed is not True:
            raise ValidationError({"rights_confirmed": "Confirm permission to publish the updated article."})
        post.rights_confirmed_at = now
        post.rights_confirmed_by = actor
    else:
        post.rights_confirmed_at = None
        post.rights_confirmed_by = None
    post.updated_by = actor
    post.edited_after_publication_at = now
    post.revision += 1
    _validate_content(post, publishing=True, rights_confirmed=rights_confirmed)
    post.save()
    record_partner_post_action(post=post, actor=actor, action="EDITED")
    return post


@transaction.atomic
def withdraw_publication(*, organization_id, post_id, actor, expected_revision):
    """Retain published content and its safety state; never hard-delete it."""
    organization, actor, capabilities = _lock_scope(
        organization_id=organization_id, actor=actor, contribution=False,
    )
    post = _locked_published(organization, post_id, expected_revision)
    _require_publication_manager(post, actor, capabilities)
    post.withdrawn_at = timezone.now()
    post.withdrawn_by = actor
    post.updated_by = actor
    post.revision += 1
    post.save()
    record_partner_post_action(post=post, actor=actor, action="WITHDRAWN")
    return post
