import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.urls import reverse

from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from api.models import (
    Claim,
    CommunitySafetyDecision,
    EvidenceSubmission,
    CommunityReportOutcome,
    ModerationCase,
    ModerationEvent,
    Organization,
    OrganizationMembership,
    Thread,
    CommunityReport,
    UserProfile,
    Notification,
)
from api.community_policy import COMMUNITY_POLICY_VERSION
from api.moderation_service import ModerationCaseError, create_moderation_case
from api.trust_service import calculate_trust_components


class SafetyCaseApiTests(APITestCase):
    def setUp(self):
        self.author = self._user("safety-author")
        self.contributor = self._user("safety-contributor")
        self.reporter_one = self._user("safety-reporter-one")
        self.reporter_two = self._user("safety-reporter-two")
        self.moderator = self._moderator("safety-moderator")
        self.other_moderator = self._moderator("safety-other-moderator")
        self.platform_admin = User.objects.create_superuser(
            username="safety-platform-admin",
            email="safety-platform-admin@example.com",
            password="test-password",
        )
        self.ordinary_user = self._user("safety-ordinary")

        self.partner_organization = Organization.objects.create(
            name="Safety API Partner",
            slug="safety-api-partner",
            organization_type=Organization.OrganizationType.FACT_CHECKING,
            verification_status=Organization.VerificationStatus.VERIFIED,
            partner_status=Organization.PartnerStatus.ACTIVE,
        )
        self.partner_lead = self._user("safety-partner-lead")
        OrganizationMembership.objects.create(
            organization=self.partner_organization,
            user=self.partner_lead,
            role=OrganizationMembership.Role.LEAD_VERIFIER,
            status=OrganizationMembership.Status.ACTIVE,
        )

        self.thread = self._thread("Primary Safety case")
        self.case = create_moderation_case(
            case_type=ModerationCase.CaseType.SAFETY,
            actor=self.reporter_one,
            source=ModerationCase.Source.USER_REPORT,
            priority=ModerationCase.Priority.HIGH,
            thread=self.thread,
        )
        self.report_one = CommunityReport.objects.create(
            thread=self.thread,
            reporter=self.reporter_one,
            reason=CommunityReport.Reason.SPAM,
            notes="Repeated promotional links.",
        )
        self.report_two = CommunityReport.objects.create(
            thread=self.thread,
            reporter=self.reporter_two,
            reason=CommunityReport.Reason.HARASSMENT,
            notes="Targeted abusive language.",
        )
        self.evidence = EvidenceSubmission.objects.create(
            thread=self.thread,
            contributor=self.contributor,
            evidence_caption="Context supplied by a contributor.",
            evidence_type=EvidenceSubmission.EvidenceType.PROVIDES_CONTEXT,
            evidence_url="https://example.com/context",
            contributor_trust_snapshot=25.0,
        )

    @staticmethod
    def _user(username):
        return User.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password="test-password",
        )

    def _moderator(self, username):
        user = self._user(username)
        user.profile.role = UserProfile.Role.MOD
        user.profile.save(update_fields=["role"])
        return user

    def _thread(self, caption, *, status_value=Thread.Status.OPEN):
        claim = Claim.objects.create(
            claim_type=Claim.ClaimType.TEXT,
            context_text=f"Claim context for {caption}.",
            verified_via=Claim.VerificationSource.PENDING,
        )
        return Thread.objects.create(
            claim=claim,
            author=self.author,
            caption=caption,
            status=status_value,
        )

    def _safety_case(
        self,
        caption,
        *,
        status_value=ModerationCase.Status.OPEN,
        priority=ModerationCase.Priority.NORMAL,
        assigned_to=None,
    ):
        case = create_moderation_case(
            case_type=ModerationCase.CaseType.SAFETY,
            actor=self.moderator,
            thread=self._thread(caption),
            priority=priority,
        )
        ModerationCase.objects.filter(pk=case.pk).update(
            status=status_value,
            assigned_to=assigned_to,
        )
        case.refresh_from_db()
        return case

    @staticmethod
    def _client_for(user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def _url(self, name, case=None):
        if case is None:
            return reverse(name)
        return reverse(name, kwargs={"case_id": case.id})

    def _claim_case(self, case=None, moderator=None):
        case = case or self.case
        moderator = moderator or self.moderator
        return self._client_for(moderator).post(
            self._url("safety_case_claim", case),
            {},
            format="json",
        )

    def test_anonymous_and_ordinary_users_are_denied(self):
        anonymous_response = APIClient().get(self._url("safety_case_queue"))
        ordinary_response = self._client_for(self.ordinary_user).get(
            self._url("safety_case_queue")
        )

        self.assertEqual(anonymous_response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(ordinary_response.status_code, status.HTTP_403_FORBIDDEN)

    def test_community_guidelines_are_public_and_versioned(self):
        response = APIClient().get(reverse("community_guidelines"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["title"], "TruthLens Community Guidelines")
        self.assertEqual(response.data["version"], "1.2")
        self.assertIsNotNone(response.data["account_enforcement"])
        self.assertIsNotNone(response.data["public_explanation"])
        self.assertEqual(len(response.data["rules"]), 7)
        self.assertIn(
            "HARASSMENT_TARGETED_ABUSE",
            {rule["code"] for rule in response.data["rules"]},
        )
        self.assertIn("verify", response.data["verification_boundary"].lower())

        version_one_one = APIClient().get(
            reverse("community_guidelines"),
            {"version": "1.1"},
        )
        self.assertEqual(version_one_one.status_code, status.HTTP_200_OK)
        self.assertEqual(version_one_one.data["version"], "1.1")
        self.assertIsNotNone(version_one_one.data["account_enforcement"])
        self.assertIsNone(version_one_one.data["public_explanation"])
        self.assertNotIn("examples", version_one_one.data["rules"][0])

        archived = APIClient().get(
            reverse("community_guidelines"),
            {"version": "1.0"},
        )
        self.assertEqual(archived.status_code, status.HTTP_200_OK)
        self.assertEqual(archived.data["version"], "1.0")
        self.assertIsNone(archived.data["account_enforcement"])
        self.assertIsNone(archived.data["public_explanation"])

        self.assertEqual(
            version_one_one.data["rules"][0]["description"],
            archived.data["rules"][0]["description"],
        )
        self.assertIn("examples", response.data["rules"][0])

        missing = APIClient().get(
            reverse("community_guidelines"),
            {"version": "9.9"},
        )
        self.assertEqual(missing.status_code, status.HTTP_404_NOT_FOUND)

    def test_partner_factual_role_cannot_access_safety_endpoints(self):
        client = self._client_for(self.partner_lead)
        requests = [
            client.get(self._url("safety_case_queue")),
            client.get(self._url("safety_case_detail", self.case)),
            client.post(self._url("safety_case_claim", self.case), {}, format="json"),
            client.post(self._url("safety_case_release", self.case), {}, format="json"),
            client.post(
                self._url("safety_case_action", self.case),
                {"action": "DISMISS"},
                format="json",
            ),
        ]

        self.assertTrue(
            all(response.status_code == status.HTTP_403_FORBIDDEN for response in requests)
        )

    def test_no_organization_role_grants_platform_safety_authority(self):
        roles = [
            OrganizationMembership.Role.OWNER,
            OrganizationMembership.Role.ADMIN,
            OrganizationMembership.Role.LEAD_VERIFIER,
            OrganizationMembership.Role.MODERATOR,
            OrganizationMembership.Role.RESEARCHER,
            OrganizationMembership.Role.CONTRIBUTOR,
        ]

        for index, role in enumerate(roles):
            user = self._user(f"safety-org-role-{index}")
            OrganizationMembership.objects.create(
                organization=self.partner_organization,
                user=user,
                role=role,
                status=OrganizationMembership.Status.ACTIVE,
            )
            response = self._client_for(user).get(self._url("safety_case_queue"))
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_platform_safety_moderator_can_read_queue(self):
        response = self._client_for(self.moderator).get(
            self._url("safety_case_queue")
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], str(self.case.id))

    def test_platform_admin_can_read_and_claim_safety_case(self):
        client = self._client_for(self.platform_admin)

        queue_response = client.get(self._url("safety_case_queue"))
        claim_response = client.post(
            self._url("safety_case_claim", self.case),
            {},
            format="json",
        )

        self.assertEqual(queue_response.status_code, status.HTTP_200_OK)
        self.assertEqual(queue_response.data["count"], 1)
        self.assertEqual(claim_response.status_code, status.HTTP_200_OK)

        self.case.refresh_from_db()
        self.assertEqual(self.case.assigned_to, self.platform_admin)


    def test_queue_contains_only_active_safety_cases(self):
        active_statuses = [
            ModerationCase.Status.OPEN,
            ModerationCase.Status.IN_REVIEW,
            ModerationCase.Status.ESCALATED,
            ModerationCase.Status.REOPENED,
        ]
        active_cases = [self.case]
        for case_status in active_statuses[1:]:
            active_cases.append(
                self._safety_case(f"Active {case_status}", status_value=case_status)
            )

        self._safety_case("Resolved", status_value=ModerationCase.Status.RESOLVED)
        self._safety_case("Cancelled", status_value=ModerationCase.Status.CANCELLED)

        evidence_case = create_moderation_case(
            case_type=ModerationCase.CaseType.EVIDENCE,
            actor=self.moderator,
            evidence_submission=self.evidence,
        )
        create_moderation_case(
            case_type=ModerationCase.CaseType.ADJUDICATION,
            actor=self.moderator,
            claim=self.thread.claim,
        )

        response = self._client_for(self.moderator).get(
            self._url("safety_case_queue")
        )
        returned_ids = {item["id"] for item in response.data["results"]}

        self.assertEqual(returned_ids, {str(case.id) for case in active_cases})
        self.assertNotIn(str(evidence_case.id), returned_ids)

    def test_queue_filters_case_status_priority_and_assignment(self):
        self.thread.status = Thread.Status.REJECTED
        self.thread.save(update_fields=["status"])
        self._safety_case(
            "Other priority",
            status_value=ModerationCase.Status.ESCALATED,
            priority=ModerationCase.Priority.NORMAL,
            assigned_to=self.other_moderator,
        )
        ModerationCase.objects.filter(pk=self.case.pk).update(
            assigned_to=self.moderator
        )

        response = self._client_for(self.moderator).get(
            self._url("safety_case_queue"),
            {
                "status": ModerationCase.Status.OPEN,
                "priority": ModerationCase.Priority.HIGH,
                "assigned": "me",
            },
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], str(self.case.id))

        unassigned_case = self._safety_case("Unassigned filter case")
        unassigned_response = self._client_for(self.moderator).get(
            self._url("safety_case_queue"),
            {"assigned": "unassigned"},
        )
        unassigned_ids = {
            item["id"] for item in unassigned_response.data["results"]
        }
        self.assertIn(str(unassigned_case.id), unassigned_ids)
        self.assertNotIn(str(self.case.id), unassigned_ids)

    def test_invalid_queue_filter_is_rejected(self):
        response = self._client_for(self.moderator).get(
            self._url("safety_case_queue"),
            {"status": ModerationCase.Status.RESOLVED},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_queue_report_summary_is_unresolved_and_bounded(self):
        resolved_report = CommunityReport.objects.create(
            thread=self.thread,
            reporter=self.ordinary_user,
            reason=CommunityReport.Reason.OTHER,
            resolved_at=self.case.created_at,
            resolution_case=self.case,
        )
        self.assertIsNotNone(resolved_report.resolved_at)

        response = self._client_for(self.moderator).get(
            self._url("safety_case_queue")
        )
        summary = response.data["results"][0]

        self.assertEqual(summary["report_count"], 2)
        self.assertEqual(
            {item["reason"]: item["count"] for item in summary["report_reason_summary"]},
            {CommunityReport.Reason.HARASSMENT: 1, CommunityReport.Reason.SPAM: 1},
        )

    def test_detail_uses_explicit_privacy_safe_shape(self):
        response = self._client_for(self.moderator).get(
            self._url("safety_case_detail", self.case)
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["thread"]["author"], {
            "id": self.author.id,
            "username": self.author.username,
        })
        self.assertEqual(len(response.data["reports"]), 2)
        for report in response.data["reports"]:
            self.assertNotIn("reporter", report)
            self.assertNotIn("reporter", report)
            self.assertNotIn("email", report)
        serialized = str(response.data)
        self.assertNotIn("trust_score", serialized)
        self.assertNotIn("capabilities", serialized)
        self.assertNotIn("metadata", serialized)
        created_event = next(
            event
            for event in response.data["events"]
            if event["event_type"] == ModerationEvent.EventType.CASE_CREATED
        )
        self.assertIsNone(created_event["actor"])

    @patch("api.trust_service.recompute_user_trust_score")
    def test_case_reports_and_actions_remain_isolated_across_review_cycles(
        self,
        recompute,
    ):
        self._claim_case()
        with self.captureOnCommitCallbacks(execute=True):
            resolved_response = self._client_for(self.moderator).post(
                self._url("safety_case_action", self.case),
                {"action": "DISMISS"},
                format="json",
            )

        original_report_ids = {
            str(self.report_one.id),
            str(self.report_two.id),
        }
        self.assertEqual(resolved_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            {report["id"] for report in resolved_response.data["reports"]},
            original_report_ids,
        )

        new_reporter = self._user("safety-later-reporter")
        later_report = CommunityReport.objects.create(
            thread=self.thread,
            reporter=new_reporter,
            reason=CommunityReport.Reason.OTHER,
            notes="A report from the later review cycle.",
        )
        later_case = create_moderation_case(
            case_type=ModerationCase.CaseType.SAFETY,
            actor=new_reporter,
            source=ModerationCase.Source.USER_REPORT,
            thread=self.thread,
        )

        client = self._client_for(self.moderator)
        old_detail = client.get(self._url("safety_case_detail", self.case))
        new_detail = client.get(self._url("safety_case_detail", later_case))

        self.assertEqual(old_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(new_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(
            {report["id"] for report in old_detail.data["reports"]},
            original_report_ids,
        )
        self.assertNotIn(
            str(later_report.id),
            {report["id"] for report in old_detail.data["reports"]},
        )
        self.assertEqual(
            {report["id"] for report in new_detail.data["reports"]},
            {str(later_report.id)},
        )

        for response in [old_detail, new_detail]:
            for report in response.data["reports"]:
                self.assertEqual(
                    set(report),
                    {
                        "id",
                        "target_type",
                        "reason",
                        "reason_label",
                        "notes",
                        "reported_at",
                    },
                )

        stale_action = client.post(
            self._url("safety_case_action", self.case),
            {"action": "DISMISS"},
            format="json",
        )

        later_case.refresh_from_db()
        later_report.refresh_from_db()
        self.assertEqual(stale_action.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(later_case.status, ModerationCase.Status.OPEN)
        self.assertIsNone(later_case.assigned_to_id)
        self.assertIsNone(later_report.resolved_at)
        self.assertIsNone(later_report.resolution_case_id)

    def test_detail_returns_404_for_unknown_or_non_safety_case(self):
        evidence_case = create_moderation_case(
            case_type=ModerationCase.CaseType.EVIDENCE,
            actor=self.moderator,
            evidence_submission=self.evidence,
        )
        client = self._client_for(self.moderator)

        unknown_response = client.get(
            reverse("safety_case_detail", kwargs={"case_id": uuid.uuid4()})
        )
        wrong_type_response = client.get(
            self._url("safety_case_detail", evidence_case)
        )

        self.assertEqual(unknown_response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(wrong_type_response.status_code, status.HTTP_404_NOT_FOUND)

    def test_claim_is_idempotent_for_same_moderator(self):
        first = self._claim_case()
        second = self._claim_case()
        self.case.refresh_from_db()

        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertEqual(self.case.assigned_to, self.moderator)
        self.assertEqual(
            self.case.events.filter(
                event_type=ModerationEvent.EventType.CASE_CLAIMED
            ).count(),
            1,
        )

    def test_second_moderator_cannot_take_claimed_case(self):
        self._claim_case()
        response = self._claim_case(moderator=self.other_moderator)
        self.case.refresh_from_db()

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(self.case.assigned_to, self.moderator)

    def test_resolved_case_cannot_be_claimed_or_released(self):
        resolved_case = self._safety_case(
            "Resolved assignment case",
            status_value=ModerationCase.Status.RESOLVED,
            assigned_to=self.moderator,
        )
        client = self._client_for(self.moderator)

        claim_response = client.post(
            self._url("safety_case_claim", resolved_case), {}, format="json"
        )
        release_response = client.post(
            self._url("safety_case_release", resolved_case), {}, format="json"
        )

        self.assertEqual(claim_response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(release_response.status_code, status.HTTP_409_CONFLICT)

    def test_only_current_assignee_can_release_case(self):
        self._claim_case()
        other_response = self._client_for(self.other_moderator).post(
            self._url("safety_case_release", self.case), {}, format="json"
        )
        owner_response = self._client_for(self.moderator).post(
            self._url("safety_case_release", self.case), {}, format="json"
        )
        repeated_response = self._client_for(self.moderator).post(
            self._url("safety_case_release", self.case), {}, format="json"
        )

        self.assertEqual(other_response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(owner_response.status_code, status.HTTP_200_OK)
        self.assertEqual(repeated_response.status_code, status.HTTP_409_CONFLICT)

    @patch("api.trust_service.recompute_user_trust_score")
    def test_dismiss_resolves_case_and_reports_but_keeps_content_visible(self, recompute):
        self._claim_case()
        with self.captureOnCommitCallbacks(execute=True):
            response = self._client_for(self.moderator).post(
                self._url("safety_case_action", self.case),
                {"action": "DISMISS"},
                format="json",
            )
        self.case.refresh_from_db()
        self.thread.refresh_from_db()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.case.status, ModerationCase.Status.RESOLVED)
        self.assertEqual(self.thread.status, Thread.Status.OPEN)
        self.assertFalse(
            CommunityReport.objects.filter(
                thread=self.thread, resolved_at__isnull=True
            ).exists()
        )
        logs = CommunityReportOutcome.objects.filter(thread=self.thread)
        self.assertEqual(logs.count(), 2)
        self.assertEqual(
            set(logs.values_list("report_outcome", flat=True)),
            {CommunityReportOutcome.ReportOutcome.NO_VIOLATION},
        )
        self.assertFalse(logs.filter(is_valid_report=True).exists())
        self.assertTrue(
            self.case.events.filter(
                event_type=ModerationEvent.EventType.SAFETY_DISMISSED
            ).exists()
        )
        decision = CommunitySafetyDecision.objects.get(moderation_case=self.case)
        self.assertEqual(decision.action, CommunitySafetyDecision.Action.DISMISS)
        notifications = Notification.objects.filter(
            notification_type=Notification.NotificationType.COMMUNITY_MODERATION_OUTCOME
        )
        self.assertEqual(
            set(notifications.values_list("recipient_id", flat=True)),
            {self.reporter_one.id, self.reporter_two.id},
        )
        self.assertGreaterEqual(recompute.call_count, 3)

    def test_remove_requires_notes(self):
        self._claim_case()
        response = self._client_for(self.moderator).post(
            self._url("safety_case_action", self.case),
            {"action": "REMOVE", "notes": "   "},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_escalate_action_is_no_longer_supported(self):
        self._claim_case()
        response = self._client_for(self.moderator).post(
            self._url("safety_case_action", self.case),
            {
                "action": "ESCALATE",
                "notes": "This legacy action should not create a new escalation.",
            },
            format="json",
        )

        self.case.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.case.status, ModerationCase.Status.OPEN)
        self.assertEqual(self.case.assigned_to, self.moderator)
        self.assertFalse(
            self.case.events.filter(
                event_type=ModerationEvent.EventType.CASE_ESCALATED
            ).exists()
        )

    @patch("api.trust_service.recompute_user_trust_score")
    def test_remove_preserves_legacy_state_audit_and_trust_effects(self, recompute):
        self._claim_case()
        with self.captureOnCommitCallbacks(execute=True):
            response = self._client_for(self.moderator).post(
                self._url("safety_case_action", self.case),
                {
                    "action": "REMOVE",
                    "violation_code": "HARASSMENT_TARGETED_ABUSE",
                    "confirmed_report_ids": [str(self.report_two.id)],
                    "notes": "Confirmed targeted abuse.",
                },
                format="json",
            )
        self.case.refresh_from_db()
        self.thread.refresh_from_db()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.case.status, ModerationCase.Status.RESOLVED)
        self.assertEqual(self.thread.status, Thread.Status.REJECTED)
        self.assertEqual(self.thread.moderated_by, self.moderator)
        self.assertEqual(self.thread.moderator_notes, "Confirmed targeted abuse.")
        self.assertTrue(
            self.case.events.filter(
                event_type=ModerationEvent.EventType.CONTENT_REMOVED
            ).exists()
        )
        decision = CommunitySafetyDecision.objects.get(moderation_case=self.case)
        self.assertEqual(decision.action, CommunitySafetyDecision.Action.REMOVE)
        self.assertEqual(decision.violation_code, "HARASSMENT_TARGETED_ABUSE")
        self.assertEqual(
            decision.policy_version,
            COMMUNITY_POLICY_VERSION,
        )
        report_one_log = CommunityReportOutcome.objects.get(
            thread=self.thread,
            reporter=self.reporter_one,
        )
        report_two_log = CommunityReportOutcome.objects.get(
            thread=self.thread,
            reporter=self.reporter_two,
        )
        self.assertEqual(
            report_one_log.report_outcome,
            CommunityReportOutcome.ReportOutcome.NOT_CONFIRMED,
        )
        self.assertFalse(report_one_log.is_valid_report)
        self.assertEqual(
            report_two_log.report_outcome,
            CommunityReportOutcome.ReportOutcome.CONFIRMED,
        )
        self.assertTrue(report_two_log.is_valid_report)
        self.assertEqual(report_one_log.safety_decision, decision)
        self.assertEqual(report_two_log.safety_decision, decision)
        called_ids = {call.args[0] for call in recompute.call_args_list}
        self.assertEqual(
            called_ids,
            {
                self.reporter_one.id,
                self.reporter_two.id,
                self.author.id,
                self.contributor.id,
            },
        )
    @patch("api.trust_service.recompute_user_trust_score")
    def test_legacy_escalated_case_can_still_be_dismissed(self, recompute):
        self._claim_case()
        ModerationCase.objects.filter(pk=self.case.pk).update(
            status=ModerationCase.Status.ESCALATED,
        )
        self.case.refresh_from_db()

        with self.captureOnCommitCallbacks(execute=True):
            response = self._client_for(self.moderator).post(
                self._url("safety_case_action", self.case),
                {
                    "action": "DISMISS",
                    "notes": "Legacy escalated case resolved after review.",
                },
                format="json",
            )

        self.case.refresh_from_db()
        self.thread.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.case.status, ModerationCase.Status.RESOLVED)
        self.assertEqual(self.thread.status, Thread.Status.OPEN)
        self.assertFalse(
            CommunityReport.objects.filter(
                thread=self.thread,
                resolved_at__isnull=True,
            ).exists()
        )
        self.assertGreaterEqual(recompute.call_count, 3)

    def test_remove_requires_violation_and_explicit_report_review(self):
        self._claim_case()
        client = self._client_for(self.moderator)

        missing_violation = client.post(
            self._url("safety_case_action", self.case),
            {
                "action": "REMOVE",
                "confirmed_report_ids": [],
                "notes": "Removal rationale.",
            },
            format="json",
        )
        missing_report_review = client.post(
            self._url("safety_case_action", self.case),
            {
                "action": "REMOVE",
                "violation_code": "HARASSMENT_TARGETED_ABUSE",
                "notes": "Removal rationale.",
            },
            format="json",
        )

        self.assertEqual(missing_violation.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("violation_code", missing_violation.data)
        self.assertEqual(missing_report_review.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("confirmed_report_ids", missing_report_review.data)

    def test_remove_allows_zero_confirmed_reports(self):
        self._claim_case()
        with self.captureOnCommitCallbacks(execute=True):
            response = self._client_for(self.moderator).post(
                self._url("safety_case_action", self.case),
                {
                    "action": "REMOVE",
                    "violation_code": "THREATS_DANGEROUS_CONDUCT",
                    "confirmed_report_ids": [],
                    "notes": "The review found a threat not identified by the reports.",
                },
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        logs = CommunityReportOutcome.objects.filter(thread=self.thread)
        self.assertEqual(logs.count(), 2)
        self.assertFalse(logs.filter(is_valid_report=True).exists())
        self.assertEqual(
            set(logs.values_list("report_outcome", flat=True)),
            {CommunityReportOutcome.ReportOutcome.NOT_CONFIRMED},
        )

    def test_moderation_outcome_is_private_and_role_specific(self):
        self._claim_case()
        with self.captureOnCommitCallbacks(execute=True):
            response = self._client_for(self.moderator).post(
                self._url("safety_case_action", self.case),
                {
                    "action": "REMOVE",
                    "violation_code": "HARASSMENT_TARGETED_ABUSE",
                    "confirmed_report_ids": [str(self.report_two.id)],
                    "notes": "Confirmed targeted abuse.",
                },
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        decision = CommunitySafetyDecision.objects.get(moderation_case=self.case)
        url = reverse(
            "community_moderation_outcome",
            kwargs={"decision_id": decision.id},
        )

        author_response = self._client_for(self.author).get(url)
        confirmed_reporter_response = self._client_for(self.reporter_two).get(url)
        unconfirmed_reporter_response = self._client_for(self.reporter_one).get(url)
        unrelated_response = self._client_for(self.ordinary_user).get(url)

        self.assertEqual(author_response.status_code, status.HTTP_200_OK)
        self.assertEqual(author_response.data["role"], "AUTHOR")
        self.assertIn("content", author_response.data)
        self.assertNotIn("report", author_response.data)
        self.assertNotIn(self.report_one.notes, str(author_response.data))
        self.assertNotIn(self.report_two.notes, str(author_response.data))

        self.assertEqual(confirmed_reporter_response.status_code, status.HTTP_200_OK)
        self.assertEqual(confirmed_reporter_response.data["role"], "REPORTER")
        self.assertTrue(
            confirmed_reporter_response.data["report"]["counts_toward_reputation"]
        )
        self.assertNotIn("content", confirmed_reporter_response.data)

        self.assertEqual(unconfirmed_reporter_response.status_code, status.HTTP_200_OK)
        self.assertFalse(
            unconfirmed_reporter_response.data["report"]["counts_toward_reputation"]
        )
        self.assertEqual(unrelated_response.status_code, status.HTTP_404_NOT_FOUND)

    def test_resolution_delivers_private_outcome_notifications(self):
        self._claim_case()
        with self.captureOnCommitCallbacks(execute=True):
            response = self._client_for(self.moderator).post(
                self._url("safety_case_action", self.case),
                {
                    "action": "REMOVE",
                    "violation_code": "HARASSMENT_TARGETED_ABUSE",
                    "confirmed_report_ids": [str(self.report_two.id)],
                    "notes": "Confirmed targeted abuse.",
                },
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        decision = CommunitySafetyDecision.objects.get(moderation_case=self.case)

        notifications = Notification.objects.filter(
            notification_type=Notification.NotificationType.COMMUNITY_MODERATION_OUTCOME
        )
        self.assertEqual(
            set(notifications.values_list("recipient_id", flat=True)),
            {self.author.id, self.reporter_one.id, self.reporter_two.id},
        )
        self.assertTrue(
            all(
                row.target_type == Notification.TargetType.MODERATION_OUTCOME
                and row.target_id == decision.id
                and row.actor_id is None
                for row in notifications
            )
        )

    def test_action_requires_assignment_owner(self):
        unassigned_response = self._client_for(self.moderator).post(
            self._url("safety_case_action", self.case),
            {"action": "DISMISS"},
            format="json",
        )
        ModerationCase.objects.filter(pk=self.case.pk).update(
            assigned_to=self.other_moderator
        )
        other_owned_response = self._client_for(self.moderator).post(
            self._url("safety_case_action", self.case),
            {"action": "DISMISS"},
            format="json",
        )

        self.assertEqual(unassigned_response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(other_owned_response.status_code, status.HTTP_409_CONFLICT)

    @patch("api.trust_service.recompute_user_trust_score")
    def test_stale_second_resolution_is_a_conflict(self, recompute):
        self._claim_case()
        client = self._client_for(self.moderator)
        first = client.post(
            self._url("safety_case_action", self.case),
            {"action": "DISMISS"},
            format="json",
        )
        second = client.post(
            self._url("safety_case_action", self.case),
            {"action": "DISMISS"},
            format="json",
        )

        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(second.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(
            self.case.events.filter(
                event_type=ModerationEvent.EventType.CASE_RESOLVED
            ).count(),
            1,
        )

    def test_action_rejects_unknown_fields_and_overlong_notes(self):
        self._claim_case()
        client = self._client_for(self.moderator)
        unknown_response = client.post(
            self._url("safety_case_action", self.case),
            {"action": "DISMISS", "thread_id": str(self.thread.id)},
            format="json",
        )
        long_response = client.post(
            self._url("safety_case_action", self.case),
            {"action": "DISMISS", "notes": "x" * 2001},
            format="json",
        )

        self.assertEqual(unknown_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(long_response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_case_endpoints_reject_unsupported_methods(self):
        client = self._client_for(self.moderator)

        self.assertEqual(
            client.post(self._url("safety_case_queue"), {}, format="json").status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        self.assertEqual(
            client.patch(
                self._url("safety_case_detail", self.case), {}, format="json"
            ).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        self.assertEqual(
            client.get(self._url("safety_case_claim", self.case)).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        self.assertEqual(
            client.get(self._url("safety_case_release", self.case)).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        self.assertEqual(
            client.get(self._url("safety_case_action", self.case)).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    @patch(
        "api.trust_service.recompute_user_trust_score",
        side_effect=RuntimeError("Trust calculation unavailable"),
    )
    def test_dismiss_remains_successful_when_direct_trust_refresh_fails(
        self,
        recompute,
    ):
        self._claim_case()

        with self.assertLogs("api.safety_review_service", level="ERROR") as logs:
            with self.captureOnCommitCallbacks(execute=True):
                response = self._client_for(self.moderator).post(
                    self._url("safety_case_action", self.case),
                    {"action": "DISMISS"},
                    format="json",
                )

        self.case.refresh_from_db()
        self.thread.refresh_from_db()
        called_ids = {call.args[0] for call in recompute.call_args_list}

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.case.status, ModerationCase.Status.RESOLVED)
        self.assertEqual(self.thread.status, Thread.Status.OPEN)
        self.assertFalse(
            CommunityReport.objects.filter(
                thread=self.thread,
                resolved_at__isnull=True,
            ).exists()
        )
        self.assertEqual(
            called_ids,
            {
                self.reporter_one.id,
                self.reporter_two.id,
                self.contributor.id,
            },
        )
        self.assertTrue(
            any(
                f"case_id={self.case.id}" in message
                and f"thread_id={self.thread.id}" in message
                for message in logs.output
            )
        )

    @patch(
        "api.trust_service.recompute_user_trust_score",
        side_effect=RuntimeError("Trust calculation unavailable"),
    )
    def test_remove_remains_successful_when_direct_trust_refresh_fails(
        self,
        recompute,
    ):
        self._claim_case()

        with self.assertLogs("api.safety_review_service", level="ERROR"):
            with self.captureOnCommitCallbacks(execute=True):
                response = self._client_for(self.moderator).post(
                    self._url("safety_case_action", self.case),
                    {
                        "action": "REMOVE",
                        "violation_code": "HARASSMENT_TARGETED_ABUSE",
                        "confirmed_report_ids": [str(self.report_two.id)],
                        "notes": "Confirmed violation.",
                    },
                    format="json",
                )

        self.case.refresh_from_db()
        self.thread.refresh_from_db()
        called_ids = {call.args[0] for call in recompute.call_args_list}

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.case.status, ModerationCase.Status.RESOLVED)
        self.assertEqual(self.thread.status, Thread.Status.REJECTED)
        self.assertEqual(
            CommunityReportOutcome.objects.filter(thread=self.thread).count(),
            2,
        )
        self.assertEqual(
            called_ids,
            {
                self.reporter_one.id,
                self.reporter_two.id,
                self.author.id,
                self.contributor.id,
            },
        )

    @patch("api.trust_service.recompute_user_trust_score")
    @patch("api.safety_review_service.resolve_safety_case")
    def test_authoritative_resolution_failure_is_not_swallowed(
        self,
        resolve_case,
        recompute,
    ):
        resolve_case.side_effect = ModerationCaseError("Resolution failed.")
        self._claim_case()

        with self.captureOnCommitCallbacks(execute=True):
            response = self._client_for(self.moderator).post(
                self._url("safety_case_action", self.case),
                {"action": "DISMISS"},
                format="json",
            )

        self.case.refresh_from_db()
        self.thread.refresh_from_db()

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(self.case.status, ModerationCase.Status.OPEN)
        self.assertEqual(self.thread.status, Thread.Status.OPEN)
        self.assertEqual(
            CommunityReport.objects.filter(
                thread=self.thread,
                resolved_at__isnull=True,
            ).count(),
            2,
        )
        recompute.assert_not_called()
