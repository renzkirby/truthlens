"""Durable institutional Safety notices, separate from partnership actions."""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .models import CommunitySafetyDecision, OrganizationMembership, PartnerSafetyNotice
from .platform_identity_service import can_participate_in_community

logger = logging.getLogger(__name__)


def persist_partner_safety_notices(*, decision, phase):
    """Called in the authoritative decision transaction; delivery is post-commit."""
    if decision.target_type != "PARTNER_POST" or decision.action != CommunitySafetyDecision.Action.REMOVE:
        return []
    organization = decision.content_organization
    admins = OrganizationMembership.objects.filter(
        organization=organization, status=OrganizationMembership.Status.ACTIVE,
        role=OrganizationMembership.Role.ADMIN, user__is_active=True,
    ).select_related("user", "user__profile")
    users = {row.user_id: row.user for row in admins if can_participate_in_community(row.user)}
    rows = []
    for user_id, user in users.items():
        row, _ = PartnerSafetyNotice.objects.get_or_create(
            decision=decision, phase=phase, recipient_id_snapshot=str(user_id),
            defaults={"recipient": user},
        )
        rows.append(row)
    if not rows:
        contact = (organization.governance_contact_email or "").strip()
        row, _ = PartnerSafetyNotice.objects.get_or_create(
            decision=decision, phase=phase, recipient_id_snapshot="",
            defaults={
                "fallback_contact": contact,
                "status": PartnerSafetyNotice.DeliveryStatus.PENDING if contact else PartnerSafetyNotice.DeliveryStatus.UNAVAILABLE,
            },
        )
        rows.append(row)
    ids = [row.pk for row in rows]
    transaction.on_commit(lambda: deliver_partner_safety_notices(ids), robust=True)
    return rows


def is_historical_partner_notice_recipient(*, decision, actor):
    return bool(
        actor and actor.is_authenticated and actor.is_active
        and can_participate_in_community(actor)
        and decision.target_type == "PARTNER_POST"
        and PartnerSafetyNotice.objects.filter(
            decision=decision, recipient=actor, phase=PartnerSafetyNotice.Phase.REMOVAL,
        ).exists()
    )


def deliver_partner_safety_notice(notice_id):
    """Best-effort delivery with durable retry state; inbox writes are idempotent.

    External email may be delivered again if a process fails after sending but
    before recording success. No article text or private rationale is emailed.
    """
    from .notification_service import Target, Type, create_notification_once
    row = PartnerSafetyNotice.objects.select_related(
        "decision__content_organization", "recipient",
    ).filter(pk=notice_id).first()
    if row is None or row.status not in {"PENDING", "FAILED"}:
        return
    decision = row.decision
    row.attempts += 1
    row.last_attempt_at = timezone.now()
    try:
        if row.recipient_id_snapshot:
            if not row.recipient_id or not can_participate_in_community(row.recipient):
                row.status = "UNAVAILABLE"
            else:
                create_notification_once(
                    recipient_id=row.recipient_id,
                    notification_type=Type.COMMUNITY_MODERATION_OUTCOME,
                    target_type=Target.MODERATION_OUTCOME,
                    target_id=decision.pk,
                    dedupe_key=f"partner-safety:{row.pk}",
                    title="Organization publication removed" if row.phase == "REMOVAL" else "Organization removal reviewed",
                    message="Platform Safety recorded a decision about your organization's publication. Sign in to review the decision and available next steps.",
                )
                row.status = "SENT"
        elif row.fallback_contact and row.fallback_contact == decision.content_organization.governance_contact_email.strip():
            count = send_mail(
                "TruthLens organization content notice",
                "TruthLens Platform Safety recorded a decision affecting an organization publication. No active administrator was available for the secure notice. Please contact TruthLens through your usual official channel to establish an authorized contact. No confidential decision details are included.",
                settings.DEFAULT_FROM_EMAIL, [row.fallback_contact], fail_silently=False,
            )
            if count != 1:
                raise RuntimeError("Email backend did not accept the notice.")
            row.status = "SENT"
        else:
            row.status = "UNAVAILABLE"
        if row.status == "SENT":
            row.delivered_at = timezone.now()
    except Exception:
        row.status = "FAILED"
        logger.exception("Partner Safety notice delivery failed for notice=%s", row.pk)
    row.save(update_fields=["status", "attempts", "last_attempt_at", "delivered_at"])


def deliver_partner_safety_notices(notice_ids):
    for notice_id in notice_ids:
        try:
            deliver_partner_safety_notice(notice_id)
        except Exception:
            logger.exception("Unable to dispatch partner Safety notice %s", notice_id)
