"""Privacy-safe read projection for Community moderation outcomes."""

from .community_policy import get_community_violation
from .community_account_enforcement_service import serialize_enforcement
from .models import (
    CommunityReportOutcome,
    CommunitySafetyDecision,
    CommunitySafetyReconsideration,
)


class CommunityModerationOutcomeNotFound(Exception):
    pass


def get_community_moderation_outcome(*, actor, decision_id):
    decision = (
        CommunitySafetyDecision.objects
        .select_related(
            "content_owner",
            "moderation_case",
            "reconsideration",
            "account_enforcement",
            "account_enforcement__review",
            "account_enforcement__review__reviewer",
            "account_enforcement__issued_by",
        )
        .filter(pk=decision_id)
        .first()
    )
    if decision is None:
        raise CommunityModerationOutcomeNotFound()

    role = None
    report_log = None
    from .community_safety_reconsideration_service import _is_decision_owner
    is_current_owner = _is_decision_owner(decision, actor)
    from .partner_safety_notice_service import historical_partner_notice_phases
    notice_phases = historical_partner_notice_phases(decision=decision, actor=actor)
    historical_recipient = bool(notice_phases)
    if is_current_owner or historical_recipient:
        role = "AUTHOR"
    # Institutional representation and a person's own report can coexist.
    # Keep the existing personal-author behavior for non-institutional targets.
    if role is None or decision.target_type == "PARTNER_POST":
        report_log = (
            CommunityReportOutcome.objects
            .filter(
                safety_decision=decision,
                reporter=actor,
            )
            .order_by("-resolved_at", "-id")
            .first()
        )
        if role is None and report_log is not None:
            role = "REPORTER"

    if role is None:
        raise CommunityModerationOutcomeNotFound()

    violation = get_community_violation(decision.violation_code)
    reconsideration = getattr(decision, "reconsideration", None)
    reconsideration_reversed = bool(
        reconsideration
        and reconsideration.outcome
        == CommunitySafetyReconsideration.Outcome.REVERSED
    )

    payload = {
        "id": str(decision.id),
        "role": role,
        "action": decision.action,
        "target": {
            "type": decision.target_type,
            "id": str(decision.target_id_snapshot),
            "thread_id": str(decision.thread_id_snapshot) if decision.thread_id_snapshot else None,
            **({"post_id": str(decision.post_id_snapshot)} if decision.post_id_snapshot else {}),
        },
        "policy": {
            "title": decision.policy_title_snapshot,
            "version": decision.policy_version,
            "violation_code": decision.violation_code or None,
            "violation_title": (
                decision.violation_label_snapshot
                or (violation["title"] if violation else None)
            ),
        },
        "rationale": decision.rationale,
        "decided_at": decision.decided_at,
        "reconsideration": (
            {
                "status": "RESOLVED" if reconsideration.outcome else "SUBMITTED",
                "outcome": reconsideration.outcome or None,
                "resolution_rationale": reconsideration.resolution_rationale,
                "submitted_at": reconsideration.submitted_at,
                "resolved_at": reconsideration.resolved_at,
                "content_restored": reconsideration_reversed,
            }
            if reconsideration
            else None
        ),
    }

    if historical_recipient and not is_current_owner and "REVIEW" not in notice_phases and report_log is None:
        # A former administrator sees only their notice phases unless they
        # have independent reporter access to the outcome. Neither grants
        # access to the private reconsideration request or review authority.
        payload["reconsideration"] = None
    if decision.post_id_snapshot and payload["reconsideration"] is not None:
        from .organization_post_service import public_organization_posts
        visible = public_organization_posts().filter(pk=decision.post_id_snapshot).exists()
        if decision.target_type == "PARTNER_COMMENT" and visible:
            from .models import OrganizationPostComment
            from .platform_identity_service import platform_staff_identity_q
            visible = OrganizationPostComment.objects.filter(pk=decision.target_id_snapshot, withdrawn_at__isnull=True, safety_removed_at__isnull=True, commenter__isnull=False).exclude(platform_staff_identity_q("commenter")).exists()
        payload["reconsideration"]["removal_reversed"] = reconsideration_reversed
        payload["reconsideration"]["content_restored"] = bool(reconsideration_reversed and visible)
    if role == "AUTHOR":
        payload["content"] = {
            "thread_id": str(decision.thread_id_snapshot) if decision.thread_id_snapshot else None,
            **({"post_id": str(decision.post_id_snapshot)} if decision.post_id_snapshot else {}),
            "target_id": str(decision.target_id_snapshot),
            "target_type": decision.target_type,
            "excerpt": decision.content_excerpt_snapshot,
            "owner_username": decision.owner_username_snapshot,
            **({"organization_id": str(decision.content_organization_id), "organization_name": decision.owner_organization_name_snapshot} if decision.content_organization_id else {}),
        }
        if reconsideration and is_current_owner:
            payload["reconsideration"]["request_statement"] = (
                reconsideration.request_statement
            )

        from .community_safety_reconsideration_service import (
            can_request_reconsideration,
        )

        payload["can_request_reconsideration"] = is_current_owner and can_request_reconsideration(
            decision=decision,
            actor=actor,
        )
        if decision.target_type == "PARTNER_POST":
            payload["institutional_notice"] = True
            payload["historical_notice_only"] = not is_current_owner
        enforcement = getattr(decision, "account_enforcement", None)
        payload["account_enforcement"] = (
            serialize_enforcement(enforcement, actor=actor)
            if enforcement is not None
            else None
        )
    if report_log is not None:
        payload["report"] = {
            "reason": report_log.reason,
            "reason_label": report_log.get_reason_display(),
            "notes": report_log.notes or "",
            "reported_at": report_log.reported_at,
            "outcome": report_log.report_outcome,
            "outcome_label": report_log.get_report_outcome_display(),
            "reputation_eligible": report_log.reputation_eligible,
            "counts_toward_reputation": bool(
                report_log.is_valid_report and report_log.reputation_eligible and not reconsideration_reversed
            ),
        }

    return payload
