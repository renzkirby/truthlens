from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from api.models import (
    CommunityReport, CommunityReportOutcome, CommunitySafetyDecision,
    ModerationCase, Organization, OrganizationMembership, OrganizationPost,
)
from api.community_policy import COMMUNITY_VIOLATIONS
from api.community_moderation_outcome_service import get_community_moderation_outcome, CommunityModerationOutcomeNotFound
from api.community_safety_reconsideration_service import submit_reconsideration, resolve_reconsideration
from api.organization_post_service import (
    create_draft, publish_draft, edit_publication, withdraw_publication,
    public_organization_posts, OrganizationPostConflict,
)
from api.organization_post_comment_service import create_post_comment, edit_post_comment, project_public_comment
from api.organization_post_safety_service import report_partner_content
from api.rich_text_schema import plain_text_to_rich_text
from api.safety_review_service import claim_safety_case, perform_safety_case_action
from api.trust_service import get_reputation_action_counts


class PartnerPostSafetyCoreTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="Partner", slug="safety-partner",
            verification_status="VERIFIED", partner_status="ACTIVE", public_profile_enabled=True)
        self.admin = User.objects.create_user(username="org-admin")
        self.publisher = User.objects.create_user(username="publisher")
        for user, role in [(self.admin, "ADMIN"), (self.publisher, "RESEARCHER")]:
            OrganizationMembership.objects.create(organization=self.org, user=user, role=role, status="ACTIVE")
        self.reader = User.objects.create_user(username="reader")
        self.reader2 = User.objects.create_user(username="reader2")
        self.reviewer = User.objects.create_superuser(username="safety-admin", email="safety@example.com", password="test")
        draft = create_draft(organization_id=self.org.pk, actor=self.publisher, content_type="POST",
            changes={"body_rich": plain_text_to_rich_text("Published content")})
        self.post = publish_draft(organization_id=self.org.pk, post_id=draft.pk, actor=self.publisher,
            expected_revision=draft.revision)

    def report(self, actor=None, comment=None):
        return report_partner_content(organization_id=self.org.pk, post_id=self.post.pk,
            actor=actor or self.reader, reason=CommunityReport.Reason.SPAM,
            comment_id=comment.pk if comment else None)

    def resolve(self, case, reports, action="REMOVE"):
        claimed = claim_safety_case(case=case, actor=self.reviewer)
        kwargs = {"violation_code": COMMUNITY_VIOLATIONS[0]["code"], "confirmed_report_ids": [r.pk for r in reports]} if action == "REMOVE" else {}
        return perform_safety_case_action(case=claimed, actor=self.reviewer, action=action, notes="Reviewed content.", **kwargs)

    def test_institutional_removal_and_frozen_report_credit(self):
        external, case = self.report()
        colleague = User.objects.create_user(username="internal-reporter")
        OrganizationMembership.objects.create(organization=self.org, user=colleague, role="RESEARCHER", status="ACTIVE")
        internal, same_case = self.report(colleague)
        self.assertEqual(case.pk, same_case.pk)
        self.assertTrue(external.reputation_eligible)
        self.assertFalse(internal.reputation_eligible)
        self.assertIsNone(case.thread_id)
        self.assertIsNone(case.organization_id)  # platform Safety, not partner verification
        with self.assertRaises(OrganizationPostConflict):
            self.report()
        with self.assertRaises(OrganizationPostConflict):
            edit_publication(organization_id=self.org.pk, post_id=self.post.pk, actor=self.publisher,
                expected_revision=self.post.revision, changes={})
        result = self.resolve(case, [external, internal])
        decision = result["decision"]
        self.assertEqual(decision.content_organization_id, self.org.pk)
        self.assertIsNone(decision.content_owner_id)
        self.assertEqual(decision.post_id_snapshot, self.post.pk)
        self.assertIsNone(decision.thread_id_snapshot)
        self.assertFalse(public_organization_posts().filter(pk=self.post.pk).exists())
        self.assertEqual(get_reputation_action_counts(self.reader)["validated_actions"], 1)
        self.assertEqual(get_reputation_action_counts(colleague)["validated_actions"], 0)
        outcome = get_community_moderation_outcome(actor=colleague, decision_id=decision.pk)
        self.assertEqual(outcome["role"], "REPORTER")
        self.assertEqual(outcome["report"]["outcome"], "CONFIRMED")
        self.assertFalse(outcome["report"]["counts_toward_reputation"])

    def test_publisher_cannot_report_own_publication_but_can_report_other_comment(self):
        with self.assertRaisesMessage(ValidationError, "You cannot report a publication you published."):
            self.report(self.publisher)
        self.assertFalse(CommunityReport.objects.filter(organization_post=self.post).exists())
        self.assertFalse(ModerationCase.objects.filter(organization_post=self.post).exists())
        # Membership changes do not erase the original publishing responsibility.
        OrganizationMembership.objects.filter(organization=self.org, user=self.publisher).update(status="LEFT")
        with self.assertRaises(ValidationError):
            self.report(self.publisher)
        comment = create_post_comment(organization_id=self.org.pk, post_id=self.post.pk, actor=self.reader,
            comment_rich=plain_text_to_rich_text("Reader comment"))
        report, _ = self.report(self.publisher, comment)
        self.assertEqual(report.target_type, "PARTNER_COMMENT")
        self.assertTrue(report.reputation_eligible)

    def test_institutional_reconsideration_preserves_independent_withdrawal(self):
        report, case = self.report()
        decision = self.resolve(case, [report])["decision"]
        with self.assertRaises(CommunityModerationOutcomeNotFound):
            get_community_moderation_outcome(actor=self.publisher, decision_id=decision.pk)
        self.assertTrue(get_community_moderation_outcome(actor=self.admin, decision_id=decision.pk)["can_request_reconsideration"])
        self.post.refresh_from_db()
        withdraw_publication(organization_id=self.org.pk, post_id=self.post.pk, actor=self.publisher, expected_revision=self.post.revision)
        submit_reconsideration(decision_id=decision.pk, actor=self.admin, request_statement="Please review the removal of this publication.")
        case.refresh_from_db()
        claimed = claim_safety_case(case=case, actor=self.reviewer)
        resolve_reconsideration(case=claimed, actor=self.reviewer, outcome="REVERSED", resolution_rationale="Original decision reversed.")
        self.post.refresh_from_db()
        self.assertIsNone(self.post.safety_removed_at)
        self.assertIsNotNone(self.post.withdrawn_at)
        self.assertFalse(public_organization_posts().filter(pk=self.post.pk).exists())
        self.assertEqual(get_reputation_action_counts(self.reader)["validated_actions"], 0)

    def test_comment_removal_is_personal_and_separate(self):
        comment = create_post_comment(organization_id=self.org.pk, post_id=self.post.pk, actor=self.reader,
            comment_rich=plain_text_to_rich_text("Comment under review"))
        with self.assertRaises(ValidationError):
            self.report(self.reader, comment)
        report, case = self.report(self.reader2, comment)
        with self.assertRaises(OrganizationPostConflict):
            edit_post_comment(organization_id=self.org.pk, post_id=self.post.pk, comment_id=comment.pk,
                actor=self.reader, expected_revision=comment.revision, comment_rich=plain_text_to_rich_text("Changed"))
        decision = self.resolve(case, [report])["decision"]
        self.assertEqual(decision.content_owner_id, self.reader.pk)
        self.assertIsNone(decision.content_organization_id)
        comment.refresh_from_db()
        self.assertTrue(project_public_comment(comment)["unavailable"])
        self.assertTrue(public_organization_posts().filter(pk=self.post.pk).exists())

    def test_dismissal_is_neutral_and_releases_edit_guard(self):
        report, case = self.report()
        result = self.resolve(case, [], action="DISMISS")
        self.assertEqual(result["decision"].action, "DISMISS")
        self.assertEqual(CommunityReportOutcome.objects.get(safety_decision=result["decision"]).report_outcome, "NO_VIOLATION")
        self.assertEqual(get_reputation_action_counts(self.reader)["resolved_actions"], 0)
        self.post.refresh_from_db()
        edit_publication(organization_id=self.org.pk, post_id=self.post.pk, actor=self.publisher,
            expected_revision=self.post.revision, changes={"body_rich": plain_text_to_rich_text("Edited")})

    def test_database_disallows_incompatible_partner_targets(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            CommunityReport.objects.create(target_type="PARTNER_COMMENT", organization_post=self.post,
                reporter=self.reader, reason="SPAM")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ModerationCase.objects.create(case_type="ADJUDICATION", organization_post=self.post)
