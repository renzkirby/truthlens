"""Partner publication target integration with existing Community Safety.

Internal report intake only until policy, notice, serializer, frontend and
storage release gates are completed. No parallel moderation case system.
"""
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import (
    CommunityReport, ModerationCase, Organization, OrganizationMembership,
    OrganizationPost, OrganizationPostComment,
)
from .moderation_service import ACTIVE_CASE_STATUSES, ensure_safety_case
from .organization_post_service import OrganizationPostAuthorizationError, OrganizationPostConflict
from .organization_post_comment_service import _visible_comment
from .organization_public_presence_service import is_public_partner_eligible
from .platform_identity_service import can_participate_in_community


def lock_partner_safety_root(post_id):
    """Lock organization then publication, before any partner Safety case lock."""
    org_id = OrganizationPost.objects.filter(pk=post_id).values_list("organization_id", flat=True).first()
    if org_id is None:
        raise OrganizationPostConflict("Publication is unavailable.")
    organization = Organization.objects.select_for_update().get(pk=org_id)
    post = OrganizationPost.objects.select_for_update().get(pk=post_id, organization=organization)
    return organization, post


def ensure_partner_target_editable(*, post, comment=None):
    queryset = ModerationCase.objects.filter(
        case_type=ModerationCase.CaseType.SAFETY,
        status__in=ACTIVE_CASE_STATUSES,
        organization_post=post,
    )
    if comment is not None:
        queryset = queryset.filter(safety_target_type="PARTNER_COMMENT", organization_post_comment=comment)
    if queryset.exists():
        raise OrganizationPostConflict("This content is under Safety review and cannot be edited.")


def can_represent_institutional_owner(*, decision, actor):
    """Current active administrators can represent their institution even when
    public presence or partnership operations are suspended. Former members
    cannot gain broad institutional access through an old publishing action.
    """
    if decision.target_type != "PARTNER_POST" or not can_participate_in_community(actor):
        return False
    return OrganizationMembership.objects.filter(
        organization_id=decision.content_organization_id, user=actor,
        status=OrganizationMembership.Status.ACTIVE, role=OrganizationMembership.Role.ADMIN,
    ).exists()


def _report_details(reason, notes):
    if reason not in set(CommunityReport.Reason.values) - {CommunityReport.Reason.INAPPROPRIATE}:
        raise ValidationError({"reason": "Choose a current Community report reason."})
    if notes is None:
        notes = ""
    if not isinstance(notes, str) or len(notes.strip()) > 1000:
        raise ValidationError({"notes": "Report details must be 1000 characters or fewer."})
    notes = notes.strip()
    if reason == CommunityReport.Reason.OTHER and len(notes) < 10:
        raise ValidationError({"notes": "Explain your concern in at least 10 characters."})
    return notes or None


@transaction.atomic
def report_partner_content(*, organization_id, post_id, actor, reason, notes=None, comment_id=None):
    if not actor or not actor.is_authenticated:
        raise OrganizationPostAuthorizationError("Sign in to report content.")
    organization, post = lock_partner_safety_root(post_id)
    if organization.pk != organization_id or not is_public_partner_eligible(organization) or not post.published_at or post.withdrawn_at or post.safety_removed_at:
        raise OrganizationPostConflict("Publication is unavailable.")
    current_actor = User.objects.filter(pk=actor.pk).first()
    if not can_participate_in_community(current_actor):
        raise OrganizationPostAuthorizationError("This account cannot report Community content.")
    # Reporting safety concerns remains available to contribution-restricted
    # accounts, matching the existing discussion report policy.
    comment = None
    reputation_eligible = True
    if comment_id is not None:
        comment = OrganizationPostComment.objects.select_for_update().filter(pk=comment_id, post=post).first()
        if comment is None or not _visible_comment(comment):
            raise OrganizationPostConflict("Comment is unavailable.")
        if comment.commenter_id == actor.pk:
            raise ValidationError("You cannot report your own comment.")
        target_type = CommunityReport.TargetType.PARTNER_COMMENT
    else:
        target_type = CommunityReport.TargetType.PARTNER_POST
        if post.published_by_id == current_actor.pk:
            raise ValidationError("You cannot report a publication you published.")
        # Freeze eligibility at intake; active affiliation or documented
        # publishing responsibility must never produce personal report credit.
        affiliated = OrganizationMembership.objects.filter(
            organization=organization, user=current_actor, status=OrganizationMembership.Status.ACTIVE,
        ).exists()
        from .organization_post_audit_service import was_partner_post_actor
        responsible = actor.pk in {post.created_by_id, post.updated_by_id, post.published_by_id} or was_partner_post_actor(post=post, user=current_actor)
        reputation_eligible = not (affiliated or responsible)
    notes = _report_details(reason, notes)
    if CommunityReport.objects.filter(
        target_type=target_type, organization_post=post, organization_post_comment=comment,
        reporter=current_actor, resolved_at__isnull=True,
    ).exists():
        raise OrganizationPostConflict("You already reported this content.")
    report = CommunityReport(
        target_type=target_type, organization_post=post, organization_post_comment=comment,
        reporter=current_actor, reason=reason, notes=notes, reputation_eligible=reputation_eligible,
    )
    report.full_clean()
    report.save()
    case = ensure_safety_case(
        target_type=target_type, organization_post=post, organization_post_comment=comment,
        actor=current_actor,
    )
    return report, case
