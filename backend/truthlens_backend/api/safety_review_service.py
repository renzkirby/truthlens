import logging
from collections import Counter

from django.db import transaction
from django.db.models import Prefetch

from .accountability_service import record_accountability_event
from .community_safety_target_service import (
    CommunitySafetyTargetError,
    get_case_target,
    target_label,
    target_state,
)
from .models import (
    AccountabilityEvent,
    CommunityReport,
    CommunitySafetyReconsideration,
    ModerationCase,
    ModerationEvent,
)
from .moderation_service import (
    ACTIVE_CASE_STATUSES,
    ModerationCaseError,
    assign_moderation_case,
    resolve_safety_case,
    unassign_moderation_case,
)
from .organization_service import PartnerCapability
from .platform_identity_service import can_review_platform_safety


logger = logging.getLogger(__name__)


class SafetyReviewError(Exception):
    pass


class SafetyReviewAuthorizationError(SafetyReviewError):
    pass


class SafetyCaseConflict(SafetyReviewError):
    pass


def ensure_can_review_safety(actor):
    if not can_review_platform_safety(actor):
        raise SafetyReviewAuthorizationError(
            "Platform Safety review authority is required."
        )


def get_safety_case_queryset(*, include_events=False):
    unresolved_reports = CommunityReport.objects.filter(
        resolved_at__isnull=True,
    ).order_by("reported_at", "id")
    case_linked_reports = CommunityReport.objects.order_by("reported_at", "id")

    queryset = (
        ModerationCase.objects.filter(
            case_type=ModerationCase.CaseType.SAFETY,
        )
        .select_related(
            "assigned_to",
            "thread",
            "thread__author",
            "thread__claim",
            "organization_post",
            "organization_post__organization",
            "organization_post_comment",
            "organization_post_comment__commenter",
            "thread_comment",
            "thread_comment__commenter",
            "evidence_submission",
            "evidence_submission__contributor",
            "community_safety_decision",
            "community_safety_decision__reconsideration",
            "community_safety_decision__account_enforcement",
            "community_safety_decision__account_enforcement__issued_by",
            "community_safety_decision__account_enforcement__review",
            "community_safety_decision__account_enforcement__review__reviewer",
        )
        .prefetch_related(
            Prefetch(
                "thread__community_reports",
                queryset=unresolved_reports,
                to_attr="unresolved_safety_reports",
            ),
            Prefetch(
                "organization_post__community_reports",
                queryset=unresolved_reports,
                to_attr="unresolved_safety_reports",
            ),
            Prefetch(
                "reports",
                queryset=case_linked_reports,
                to_attr="case_linked_safety_reports",
            ),
        )
    )

    if include_events:
        queryset = queryset.prefetch_related(
            Prefetch(
                "events",
                queryset=(
                    ModerationEvent.objects.select_related("actor", "case").order_by(
                        "-created_at",
                        "-id",
                    )
                ),
                to_attr="recent_safety_events",
            )
        )

    return queryset


def get_safety_case_queue(*, actor, filters):
    ensure_can_review_safety(actor)

    queryset = get_safety_case_queryset().filter(
        status__in=ACTIVE_CASE_STATUSES,
    )

    if filters.get("target_type"):
        queryset = queryset.filter(safety_target_type=filters["target_type"])

    if filters.get("status"):
        queryset = queryset.filter(status=filters["status"])

    if filters.get("priority"):
        queryset = queryset.filter(priority=filters["priority"])

    if filters.get("assigned") == "me":
        queryset = queryset.filter(assigned_to=actor)
    elif filters.get("assigned") == "unassigned":
        queryset = queryset.filter(assigned_to__isnull=True)

    return queryset.order_by("-created_at", "id")


def _get_locked_safety_case(case):
    try:
        return (
            ModerationCase.objects.select_for_update(of=("self",))
            .select_related(
                "thread",
                "thread_comment",
                "evidence_submission",
            )
            .get(
                pk=case.pk,
                case_type=ModerationCase.CaseType.SAFETY,
            )
        )
    except ModerationCase.DoesNotExist as error:
        raise SafetyCaseConflict(
            "This Safety case is no longer available."
        ) from error


def _ensure_active_case(case):
    if case.status not in ACTIVE_CASE_STATUSES:
        raise SafetyCaseConflict(
            "This Safety case is no longer active."
        )


def _ensure_case_owner(case, actor):
    if case.assigned_to_id is None:
        raise SafetyCaseConflict(
            "Claim this Safety case before taking action."
        )

    if case.assigned_to_id != actor.pk:
        raise SafetyCaseConflict(
            "This Safety case is assigned to another reviewer."
        )


def _case_target_arguments(case):
    return {
        "target_type": case.safety_target_type,
        "comment": (
            case.thread_comment
            if case.safety_target_type == ModerationCase.SafetyTargetType.COMMENT
            else None
        ),
        **({"organization_post": case.organization_post, "organization_post_comment": case.organization_post_comment} if case.organization_post_id else {}),
        "evidence_submission": (
            case.evidence_submission
            if case.safety_target_type == ModerationCase.SafetyTargetType.EVIDENCE
            else None
        ),
    }


def _case_accountability_context(case):
    target_id = None
    if case.safety_target_type == ModerationCase.SafetyTargetType.THREAD:
        target_id = case.thread_id
    elif case.safety_target_type == ModerationCase.SafetyTargetType.COMMENT:
        target_id = case.thread_comment_id
    elif case.safety_target_type == ModerationCase.SafetyTargetType.EVIDENCE:
        target_id = case.evidence_submission_id
    elif case.safety_target_type == "PARTNER_POST":
        target_id = case.organization_post_id
    elif case.safety_target_type == "PARTNER_COMMENT":
        target_id = case.organization_post_comment_id

    return {
        "thread_id": str(case.thread_id) if case.thread_id else None,
        **({"post_id": str(case.organization_post_id)} if case.organization_post_id else {}),
        "target_type": case.safety_target_type,
        "target_id": str(target_id) if target_id else None,
    }


def claim_safety_case(*, case, actor):
    ensure_can_review_safety(actor)

    with transaction.atomic():
        locked_case = _get_locked_safety_case(case)
        _ensure_active_case(locked_case)

        if locked_case.assigned_to_id == actor.pk:
            return locked_case

        if locked_case.assigned_to_id is not None:
            raise SafetyCaseConflict(
                "This Safety case is assigned to another reviewer."
            )

        claimed_case = assign_moderation_case(
            locked_case,
            assignee=actor,
            actor=actor,
        )
        record_accountability_event(
            action_type=AccountabilityEvent.ActionType.SAFETY_CASE_CLAIMED,
            resource_type=AccountabilityEvent.ResourceType.MODERATION_CASE,
            resource_id=claimed_case.pk,
            authority_scope=AccountabilityEvent.AuthorityScope.PLATFORM,
            actor=actor,
            capability=PartnerCapability.REVIEW_SAFETY,
            previous_state={"assigned_to_id": None, "status": locked_case.status},
            new_state={"assigned_to_id": str(actor.pk), "status": claimed_case.status},
            context=_case_accountability_context(claimed_case),
        )
        return claimed_case


def release_safety_case(*, case, actor):
    ensure_can_review_safety(actor)

    with transaction.atomic():
        locked_case = _get_locked_safety_case(case)
        _ensure_active_case(locked_case)
        _ensure_case_owner(locked_case, actor)
        released_case = unassign_moderation_case(
            locked_case,
            actor=actor,
        )
        record_accountability_event(
            action_type=AccountabilityEvent.ActionType.SAFETY_CASE_RELEASED,
            resource_type=AccountabilityEvent.ResourceType.MODERATION_CASE,
            resource_id=released_case.pk,
            authority_scope=AccountabilityEvent.AuthorityScope.PLATFORM,
            actor=actor,
            capability=PartnerCapability.REVIEW_SAFETY,
            previous_state={
                "assigned_to_id": str(actor.pk),
                "status": locked_case.status,
            },
            new_state={"assigned_to_id": None, "status": released_case.status},
            context=_case_accountability_context(released_case),
        )
        return released_case


def _ensure_not_pending_reconsideration(case):
    if CommunitySafetyReconsideration.objects.filter(
        safety_decision__moderation_case=case,
        outcome="",
    ).exists():
        raise SafetyCaseConflict(
            "This Safety case is a reconsideration review. "
            "Use the reconsideration decision controls."
        )


def perform_safety_case_action(
    *,
    case,
    actor,
    action,
    notes="",
    violation_code="",
    confirmed_report_ids=None,
):
    ensure_can_review_safety(actor)

    if not case.thread_id and not case.organization_post_id:
        raise SafetyCaseConflict(
            "This Safety case no longer has reviewable Community content."
        )

    if action not in {"DISMISS", "REMOVE"}:
        raise SafetyCaseConflict(
            "Safety actions must resolve the case by dismissing it or removing content."
        )

    with transaction.atomic():
        if case.organization_post_id:
            from .organization_post_safety_service import lock_partner_safety_root
            lock_partner_safety_root(case.organization_post_id)
        locked_case = _get_locked_safety_case(case)
        _ensure_active_case(locked_case)
        _ensure_case_owner(locked_case, actor)
        _ensure_not_pending_reconsideration(locked_case)
        previous_case_status = locked_case.status

        try:
            target_before = get_case_target(locked_case, lock=True)
        except CommunitySafetyTargetError as error:
            raise SafetyCaseConflict(str(error)) from error
        previous_target_state = target_state(
            locked_case.safety_target_type,
            target_before,
        )

        try:
            result = resolve_safety_case(
                thread=locked_case.thread,
                actor=actor,
                action=action,
                notes=notes,
                violation_code=violation_code,
                confirmed_report_ids=confirmed_report_ids,
                **_case_target_arguments(locked_case),
            )
        except ModerationCaseError as error:
            raise SafetyCaseConflict(str(error)) from error

        result["action"] = action
        resolved_case = result["case"]
        resolved_thread = result["thread"]
        resolved_target = result["target"]
        decision = result.get("decision")
        action_type = (
            AccountabilityEvent.ActionType.SAFETY_CONTENT_REMOVED
            if action == "REMOVE"
            else AccountabilityEvent.ActionType.SAFETY_DISMISSED
        )
        context = {
            **_case_accountability_context(resolved_case),
            "decision_id": str(decision.pk) if decision else None,
            "confirmed_report_count": len(
                result.get("confirmed_reporter_ids", set())
            ),
        }
        if decision:
            context.update(
                {
                    "violation_code": decision.violation_code or None,
                    "policy_version": decision.policy_version,
                }
            )

        record_accountability_event(
            action_type=action_type,
            resource_type=AccountabilityEvent.ResourceType.MODERATION_CASE,
            resource_id=resolved_case.pk,
            authority_scope=AccountabilityEvent.AuthorityScope.PLATFORM,
            actor=actor,
            capability=PartnerCapability.REVIEW_SAFETY,
            previous_state={
                "case_status": previous_case_status,
                **previous_target_state,
            },
            new_state={
                "case_status": resolved_case.status,
                **target_state(
                    resolved_case.safety_target_type,
                    resolved_target,
                ),
            },
            reason_code=action,
            notes=notes,
            context=context,
        )
        if decision and decision.target_type == "PARTNER_POST" and action == "REMOVE":
            from .partner_safety_notice_service import persist_partner_safety_notices
            persist_partner_safety_notices(decision=decision, phase="REMOVAL")
        return result


def schedule_safety_resolution_notifications(result):
    decision = result.get("decision")
    if decision is None:
        return

    report_outcomes = tuple(result.get("report_outcomes", ()))
    content_owner_id = result.get("content_owner_id")

    def deliver():
        try:
            from .notification_service import (
                Target,
                Type,
                create_notification_once,
            )
        except Exception:
            logger.exception(
                "Failed to load Community moderation notification service "
                "for decision_id=%s.",
                decision.pk,
            )
            return

        if decision.action == "REMOVE" and content_owner_id:
            try:
                create_notification_once(
                    recipient_id=content_owner_id,
                    notification_type=Type.COMMUNITY_MODERATION_OUTCOME,
                    target_type=Target.MODERATION_OUTCOME,
                    target_id=decision.pk,
                    dedupe_key=f"community-safety:{decision.pk}:author",
                    title=f"Your {target_label(decision.target_type)} was removed",
                    message=(
                        "Platform Safety found a Community Guidelines violation: "
                        f"{decision.violation_label_snapshot}. "
                        "Open the moderation outcome to review the reason and policy."
                    ),
                )
            except Exception:
                logger.exception(
                    "Failed Community moderation author notification "
                    "for decision_id=%s user_id=%s.",
                    decision.pk,
                    content_owner_id,
                )

        for report in report_outcomes:
            reporter_id = report["reporter_id"]
            outcome = report["outcome"]
            if outcome == "CONFIRMED" and not report.get("reputation_eligible", True):
                title = "Your report was confirmed"
                message = "Platform Safety confirmed the issue. Reports on your own organization’s publications do not count toward personal Community reputation."
            elif outcome == "CONFIRMED":
                title = "Your report was confirmed"
                message = (
                    "Platform Safety removed the reported content and confirmed "
                    "that your report identified the policy issue. This report "
                    "counts toward your Community reputation."
                )
            elif outcome == "NOT_CONFIRMED":
                title = "The content you reported was removed"
                message = (
                    "Platform Safety removed the content for a Community Guidelines "
                    "violation, but your report did not identify the issue that was "
                    "confirmed. Your Community reputation was not changed."
                )
            else:
                title = "Your report was reviewed"
                message = (
                    "Platform Safety did not find a Community Guidelines violation. "
                    "Your Community reputation was not changed."
                )

            try:
                create_notification_once(
                    recipient_id=reporter_id,
                    notification_type=Type.COMMUNITY_MODERATION_OUTCOME,
                    target_type=Target.MODERATION_OUTCOME,
                    target_id=decision.pk,
                    dedupe_key=(
                        f"community-safety:{decision.pk}:report:{report['report_id']}"
                    ),
                    title=title,
                    message=message,
                )
            except Exception:
                logger.exception(
                    "Failed Community moderation reporter notification "
                    "for decision_id=%s report_id=%s user_id=%s.",
                    decision.pk,
                    report["report_id"],
                    reporter_id,
                )

    transaction.on_commit(deliver, robust=True)


def schedule_safety_resolution_trust_updates(result, *, action=None):
    resolved_action = action or result.get("action")
    targets = [
        ("reporter", reporter_id)
        for reporter_id in result.get("reporter_ids", set())
    ]

    if resolved_action == "REMOVE" and result.get("content_owner_id"):
        targets.append(("content_owner", result["content_owner_id"]))

    targets.extend(
        ("evidence_contributor", contributor_id)
        for contributor_id in result.get("contributor_ids", set())
    )

    # The same account can legitimately appear in more than one affected role
    # (for example reporter and evidence contributor). Recompute each user only
    # once per committed Safety resolution.
    deduped_targets = []
    seen_user_ids = set()
    for target_type, user_id in targets:
        if user_id in seen_user_ids:
            continue
        seen_user_ids.add(user_id)
        deduped_targets.append((target_type, user_id))
    targets = deduped_targets

    case = result.get("case")
    thread = result.get("thread")
    case_id = getattr(case, "pk", None)
    thread_id = getattr(thread, "pk", None)

    def refresh_trust_scores():
        try:
            from .trust_service import recompute_user_trust_score
        except Exception:
            logger.exception(
                "Failed to load post-commit Safety Trust recomputation "
                "service for case_id=%s thread_id=%s action=%s.",
                case_id,
                thread_id,
                resolved_action,
            )
            return

        for target_type, user_id in targets:
            try:
                recompute_user_trust_score(user_id)
            except Exception:
                logger.exception(
                    "Failed post-commit Safety Trust recomputation for "
                    "user_id=%s target_type=%s case_id=%s thread_id=%s "
                    "action=%s.",
                    user_id,
                    target_type,
                    case_id,
                    thread_id,
                    resolved_action,
                )

    transaction.on_commit(refresh_trust_scores, robust=True)


def summarize_report_reasons(reports):
    counts = Counter(report.reason for report in reports)
    labels = dict(CommunityReport.Reason.choices)

    return [
        {
            "reason": reason,
            "reason_label": labels.get(reason, reason),
            "count": count,
        }
        for reason, count in sorted(counts.items())
    ]
