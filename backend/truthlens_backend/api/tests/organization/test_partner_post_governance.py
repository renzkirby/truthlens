from io import BytesIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from PIL import Image

from api.models import (
    AccountabilityEvent, CommunityReport, Organization, OrganizationMembership,
    PartnerSafetyNotice, Notification,
)
from api.community_policy import COMMUNITY_VIOLATIONS
from api.community_moderation_outcome_service import get_community_moderation_outcome
from api.community_safety_reconsideration_service import submit_reconsideration, resolve_reconsideration, CommunitySafetyReconsiderationNotFound
from api.organization_post_service import (
    create_draft, update_draft, publish_draft, edit_publication, OrganizationPostAuthorizationError,
)
from api.organization_post_safety_service import report_partner_content
from api.organization_post_media_service import replace_post_image, read_safety_post_image
from api.partner_safety_notice_service import deliver_partner_safety_notice
from api.rich_text_schema import plain_text_to_rich_text
from api.safety_review_service import claim_safety_case, perform_safety_case_action, get_safety_case_queryset
from api.serializers import SafetyCaseDetailSerializer
from api.tests.organization.test_organization_post_management import MemoryStorage


class PartnerPostGovernanceTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="Partner", slug="partner-governance-test",
            verification_status="VERIFIED", partner_status="ACTIVE", public_profile_enabled=True)
        self.admin = self.member("admin", "ADMIN")
        self.publisher = self.member("publisher", "RESEARCHER")
        self.reader = User.objects.create_user(username="reader")
        self.staff = User.objects.create_superuser(username="staff", email="staff@example.com", password="test")
        self.draft = create_draft(organization_id=self.org.pk, actor=self.publisher, content_type="POST",
            changes={"body_rich": plain_text_to_rich_text("Published content")})

    def member(self, username, role):
        user = User.objects.create_user(username=username)
        OrganizationMembership.objects.create(organization=self.org, user=user, role=role, status="ACTIVE")
        return user

    def publish(self, draft=None):
        draft = draft or self.draft
        return publish_draft(organization_id=self.org.pk, post_id=draft.pk, actor=self.publisher, expected_revision=draft.revision)

    def report(self, post, actor=None):
        return report_partner_content(organization_id=self.org.pk, post_id=post.pk, actor=actor or self.reader, reason="SPAM")

    def remove(self, case, report):
        claimed = claim_safety_case(case=case, actor=self.staff)
        return perform_safety_case_action(case=claimed, actor=self.staff, action="REMOVE",
            notes="Policy violation confirmed.", violation_code=COMMUNITY_VIOLATIONS[0]["code"],
            confirmed_report_ids=[report.pk])["decision"]

    def test_historical_editor_has_no_reputation_credit(self):
        editor = self.member("editor", "VERIFICATION_REVIEWER")
        draft = update_draft(organization_id=self.org.pk, post_id=self.draft.pk, actor=editor,
            expected_revision=self.draft.revision, changes={"body_rich": plain_text_to_rich_text("Edited")})
        post = self.publish(draft)
        OrganizationMembership.objects.filter(user=editor, organization=self.org).update(status="LEFT")
        report, _ = self.report(post, editor)
        self.assertFalse(report.reputation_eligible)
        events = AccountabilityEvent.objects.filter(resource_type="PARTNER_POST", resource_id=str(post.pk))
        self.assertEqual(set(events.values_list("reason_code", flat=True)), {"DRAFT_CREATED", "DRAFT_SAVED", "PUBLISHED"})
        self.assertTrue(events.filter(actor=editor, reason_code="DRAFT_SAVED").exists())

    def test_notice_durable_recipient_and_idempotent_delivery(self):
        post = self.publish()
        report, case = self.report(post)
        with patch("api.partner_safety_notice_service.deliver_partner_safety_notices"):
            with self.captureOnCommitCallbacks(execute=True):
                decision = self.remove(case, report)
        notice = PartnerSafetyNotice.objects.get(decision=decision, phase="REMOVAL")
        self.assertEqual(notice.recipient, self.admin)
        self.assertEqual(notice.status, "PENDING")
        deliver_partner_safety_notice(notice.pk)
        deliver_partner_safety_notice(notice.pk)
        notice.refresh_from_db()
        self.assertEqual(notice.status, "SENT")
        self.assertEqual(Notification.objects.filter(recipient=self.admin, dedupe_key=f"partner-safety:{notice.pk}").count(), 1)

    def test_former_notice_recipient_can_read_only_original_outcome(self):
        report, case = self.report(self.publish())
        decision = self.remove(case, report)
        OrganizationMembership.objects.filter(user=self.admin, organization=self.org).update(status="LEFT")
        current = self.member("new-admin", "ADMIN")
        historical = get_community_moderation_outcome(actor=self.admin, decision_id=decision.pk)
        self.assertTrue(historical["historical_notice_only"])
        self.assertFalse(historical["can_request_reconsideration"])
        with self.assertRaises(CommunitySafetyReconsiderationNotFound):
            submit_reconsideration(decision_id=decision.pk, actor=self.admin, request_statement="Review this removal please.")
        self.assertTrue(get_community_moderation_outcome(actor=current, decision_id=decision.pk)["can_request_reconsideration"])
        submit_reconsideration(decision_id=decision.pk, actor=current, request_statement="Review the original decision please.")
        case.refresh_from_db()
        claimed = claim_safety_case(case=case, actor=self.staff)
        resolve_reconsideration(case=claimed, actor=self.staff, outcome="UPHELD", resolution_rationale="Original decision upheld.")
        self.assertTrue(PartnerSafetyNotice.objects.filter(decision=decision, phase="REVIEW", recipient=current).exists())
        self.assertFalse(PartnerSafetyNotice.objects.filter(decision=decision, phase="REVIEW", recipient=self.admin).exists())
        self.assertIsNone(get_community_moderation_outcome(actor=self.admin, decision_id=decision.pk)["reconsideration"])
        OrganizationMembership.objects.filter(user=current, organization=self.org).update(status="LEFT")
        historical_review = get_community_moderation_outcome(actor=current, decision_id=decision.pk)
        self.assertEqual(historical_review["reconsideration"]["outcome"], "UPHELD")
        self.assertNotIn("request_statement", historical_review["reconsideration"])
        self.assertFalse(historical_review["can_request_reconsideration"])

    def test_fallback_is_durable_and_contains_no_private_content(self):
        post = self.publish()
        OrganizationMembership.objects.filter(user=self.admin, organization=self.org).update(status="LEFT")
        self.org.governance_contact_email = "contact@example.com"
        self.org.save(update_fields=["governance_contact_email"])
        report, case = self.report(post)
        decision = self.remove(case, report)
        notice = PartnerSafetyNotice.objects.get(decision=decision)
        self.assertIsNone(notice.recipient_id)
        self.assertEqual(notice.fallback_contact, "contact@example.com")
        with patch("api.partner_safety_notice_service.send_mail", return_value=1) as mail:
            deliver_partner_safety_notice(notice.pk)
        self.assertNotIn(post.body, mail.call_args.args[1])
        notice.refresh_from_db()
        self.assertEqual(notice.status, "SENT")

    def test_safety_serializers_and_review_media(self):
        storage = MemoryStorage()
        buf = BytesIO()
        Image.new("RGB", (32, 32), "white").save(buf, "PNG")
        buf.seek(0)
        draft = replace_post_image(organization_id=self.org.pk, post_id=self.draft.pk, actor=self.publisher,
            expected_revision=self.draft.revision, uploaded_file=buf, alt="Poster",
            rights_confirmed=True, storage=storage)
        post = self.publish(draft)
        report, case = self.report(post)
        data = SafetyCaseDetailSerializer(get_safety_case_queryset(include_events=True).get(pk=case.pk)).data
        self.assertEqual(data["report_count"], 1)
        self.assertEqual(data["target"]["organization"]["name"], self.org.name)
        self.assertIsNone(data["target"]["owner"])
        self.assertEqual(data["partner_content"]["body"], post.body)
        self.assertTrue(data["partner_content"]["image_available"])
        with self.assertRaises(OrganizationPostAuthorizationError):
            read_safety_post_image(case_id=case.pk, actor=self.reader, storage=storage)
        self.assertTrue(read_safety_post_image(case_id=case.pk, actor=self.staff, storage=storage).startswith(b"\x89PNG"))
        self.remove(case, report)
        data = SafetyCaseDetailSerializer(get_safety_case_queryset().get(pk=case.pk)).data
        self.assertFalse(data["account_enforcement_available"])
