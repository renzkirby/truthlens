from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from api import tasks
from api.models import Claim, VerificationRun
from api.verification.runs import (
    CURRENT_VERIFICATION_PIPELINE_VERSION,
    InvalidVerificationRunTransition,
    abstain_verification_run,
    cancel_verification_run,
    complete_verification_run,
    create_verification_run,
    fail_verification_run,
    request_verification_cancellation,
    start_verification_run,
    update_verification_progress,
    verification_cancellation_requested,
)


class VerificationRunLifecycleTests(TestCase):
    def setUp(self):
        self.claim = Claim.objects.create(
            claim_type=Claim.ClaimType.TEXT,
            context_text="Example claim.",
        )

        self.user = User.objects.create_user(
            username="verification-user",
            password="test-password",
        )

    def test_create_verification_run_is_pending(
        self,
    ):
        run = create_verification_run(
            self.claim,
            triggered_by=self.user,
            pipeline_version="test-2.0.0",
        )

        self.assertEqual(
            run.status,
            VerificationRun.Status.PENDING,
        )
        self.assertEqual(
            run.claim,
            self.claim,
        )
        self.assertEqual(
            run.triggered_by,
            self.user,
        )
        self.assertEqual(
            run.pipeline_version,
            "test-2.0.0",
        )
        self.assertIsNone(run.started_at)
        self.assertIsNone(run.completed_at)

    def test_default_run_uses_current_pipeline_version(self):
        run = create_verification_run(self.claim)
        self.assertEqual(
            run.pipeline_version,
            CURRENT_VERIFICATION_PIPELINE_VERSION,
        )

    def test_create_verification_run_starts_with_reader_progress_queued(self):
        run = create_verification_run(self.claim)

        self.assertEqual(
            run.progress_stage,
            VerificationRun.ProgressStage.QUEUED,
        )
        self.assertIsNone(run.cancel_requested_at)

    def test_progress_stage_can_advance_while_run_is_active(self):
        run = start_verification_run(create_verification_run(self.claim))

        run = update_verification_progress(
            run,
            VerificationRun.ProgressStage.REVIEWING_EVIDENCE,
        )

        self.assertEqual(
            run.progress_stage,
            VerificationRun.ProgressStage.REVIEWING_EVIDENCE,
        )

    def test_progress_does_not_advance_after_cancellation_requested(self):
        run = start_verification_run(create_verification_run(self.claim))
        run = request_verification_cancellation(run)

        unchanged = update_verification_progress(
            run,
            VerificationRun.ProgressStage.FINALIZING_RESULT,
        )

        self.assertEqual(
            unchanged.progress_stage,
            VerificationRun.ProgressStage.QUEUED,
        )
        self.assertIsNotNone(unchanged.cancel_requested_at)

    def test_pending_cancellation_request_cancels_immediately(self):
        run = create_verification_run(self.claim)

        run = request_verification_cancellation(run)

        self.assertEqual(run.status, VerificationRun.Status.CANCELLED)
        self.assertIsNotNone(run.cancel_requested_at)
        self.assertTrue(verification_cancellation_requested(run))

    def test_running_cancellation_request_is_cooperative(self):
        run = start_verification_run(create_verification_run(self.claim))

        run = request_verification_cancellation(run)

        self.assertEqual(run.status, VerificationRun.Status.RUNNING)
        self.assertIsNotNone(run.cancel_requested_at)
        self.assertTrue(verification_cancellation_requested(run))

    def test_worker_checkpoint_finalizes_running_cancellation(self):
        run = start_verification_run(create_verification_run(self.claim))
        run = request_verification_cancellation(run)

        should_continue = tasks._verification_checkpoint(
            run,
            VerificationRun.ProgressStage.FINALIZING_RESULT,
        )

        self.assertFalse(should_continue)
        run.refresh_from_db()
        self.assertEqual(run.status, VerificationRun.Status.CANCELLED)
        self.assertIsNotNone(run.completed_at)

    def test_late_evaluator_cannot_persist_after_cancellation_request(self):
        run = start_verification_run(create_verification_run(self.claim))
        request_verification_cancellation(run)

        result = tasks._save_claim(
            self.claim.pk,
            {
                "verdict": "FACT",
                "summary": "A late evaluator result.",
                "confidence_score": 90,
            },
            "Live Web Search",
            "Example claim.",
            [],
        )

        self.assertIsNone(result)
        self.claim.refresh_from_db()
        self.assertIsNone(self.claim.ai_verdict)
        self.assertIsNone(self.claim.ai_summary)

    def test_requested_cancellation_wins_terminal_transition_race(self):
        transitions = (
            ("complete", lambda run: complete_verification_run(run)),
            (
                "abstain",
                lambda run: abstain_verification_run(
                    run,
                    abstention_reason=VerificationRun.AbstentionReason.OUT_OF_SCOPE,
                ),
            ),
            (
                "fail",
                lambda run: fail_verification_run(
                    run,
                    failure_stage="runtime",
                    failure_code="TEST_FAILURE",
                ),
            ),
        )

        for name, transition in transitions:
            with self.subTest(transition=name):
                run = start_verification_run(create_verification_run(self.claim))
                run = request_verification_cancellation(run)

                run = transition(run)

                self.assertEqual(run.status, VerificationRun.Status.CANCELLED)
                self.assertIsNotNone(run.cancel_requested_at)
                self.assertIsNotNone(run.completed_at)
                self.assertIsNone(run.failure_code)
                self.assertIsNone(run.abstention_reason)

    def test_cancel_request_is_idempotent_after_pending_run_cancelled(self):
        run = request_verification_cancellation(
            create_verification_run(self.claim)
        )

        repeated = request_verification_cancellation(run)

        self.assertEqual(repeated.status, VerificationRun.Status.CANCELLED)
        self.assertEqual(repeated.cancel_requested_at, run.cancel_requested_at)

    def test_start_transitions_pending_to_running(
        self,
    ):
        run = create_verification_run(self.claim)

        run = start_verification_run(run)

        self.assertEqual(
            run.status,
            VerificationRun.Status.RUNNING,
        )
        self.assertIsNotNone(run.started_at)
        self.assertIsNone(run.completed_at)

    def test_complete_transitions_running_to_completed(
        self,
    ):
        run = start_verification_run(create_verification_run(self.claim))

        run = complete_verification_run(run)

        self.assertEqual(
            run.status,
            VerificationRun.Status.COMPLETED,
        )
        self.assertIsNotNone(run.completed_at)

    def test_abstain_transitions_running_to_abstained(
        self,
    ):
        run = start_verification_run(create_verification_run(self.claim))

        run = abstain_verification_run(run)

        self.assertEqual(
            run.status,
            VerificationRun.Status.ABSTAINED,
        )
        self.assertIsNotNone(run.completed_at)
        self.assertIsNone(run.abstention_reason)

    def test_abstain_persists_explicit_reason_under_row_lock(self):
        run = start_verification_run(create_verification_run(self.claim))
        manager = VerificationRun.objects

        with patch.object(
            manager,
            "select_for_update",
            wraps=manager.select_for_update,
        ) as select_for_update:
            run = abstain_verification_run(
                run,
                abstention_reason=VerificationRun.AbstentionReason.OUT_OF_SCOPE,
            )

        self.assertEqual(run.status, VerificationRun.Status.ABSTAINED)
        self.assertEqual(
            run.abstention_reason,
            VerificationRun.AbstentionReason.OUT_OF_SCOPE,
        )
        select_for_update.assert_called_once_with()

    def test_fail_records_failure_metadata(
        self,
    ):
        run = start_verification_run(create_verification_run(self.claim))

        run = fail_verification_run(
            run,
            failure_stage="gfc_search",
            failure_code="PROVIDER_ERROR",
            failure_message=("Google Fact Check unavailable."),
        )

        self.assertEqual(
            run.status,
            VerificationRun.Status.FAILED,
        )
        self.assertIsNotNone(run.completed_at)
        self.assertEqual(
            run.failure_stage,
            "gfc_search",
        )
        self.assertEqual(
            run.failure_code,
            "PROVIDER_ERROR",
        )
        self.assertEqual(
            run.failure_message,
            ("Google Fact Check unavailable."),
        )
        self.assertIsNone(run.abstention_reason)

    def test_pending_run_can_be_cancelled(
        self,
    ):
        run = create_verification_run(self.claim)

        run = cancel_verification_run(run)

        self.assertEqual(
            run.status,
            VerificationRun.Status.CANCELLED,
        )
        self.assertIsNotNone(run.completed_at)

    def test_running_run_can_be_cancelled(
        self,
    ):
        run = start_verification_run(create_verification_run(self.claim))

        run = cancel_verification_run(run)

        self.assertEqual(
            run.status,
            VerificationRun.Status.CANCELLED,
        )
        self.assertIsNotNone(run.completed_at)

    def test_completed_run_cannot_be_started_again(
        self,
    ):
        run = complete_verification_run(
            start_verification_run(create_verification_run(self.claim))
        )

        with self.assertRaises(InvalidVerificationRunTransition):
            start_verification_run(run)

    def test_pending_run_cannot_be_completed(
        self,
    ):
        run = create_verification_run(self.claim)

        with self.assertRaises(InvalidVerificationRunTransition):
            complete_verification_run(run)

    def test_failed_run_is_terminal(
        self,
    ):
        run = fail_verification_run(
            start_verification_run(create_verification_run(self.claim)),
            failure_stage="runtime",
            failure_code="TEST_FAILURE",
        )

        with self.assertRaises(InvalidVerificationRunTransition):
            complete_verification_run(run)

    def test_cancel_clears_failure_metadata(
        self,
    ):
        run = create_verification_run(self.claim)

        run.failure_stage = "old_stage"
        run.failure_code = "OLD_ERROR"
        run.failure_message = "Old failure."
        run.save(
            update_fields=[
                "failure_stage",
                "failure_code",
                "failure_message",
            ]
        )

        run = cancel_verification_run(run)

        self.assertEqual(
            run.status,
            VerificationRun.Status.CANCELLED,
        )
        self.assertIsNone(run.failure_stage)
        self.assertIsNone(run.failure_code)
        self.assertIsNone(run.failure_message)

    def test_start_and_terminal_non_abstention_transitions_clear_stale_reason(self):
        transition_cases = (
            ("start", None),
            ("complete", complete_verification_run),
            ("fail", fail_verification_run),
            ("cancel", cancel_verification_run),
        )
        for name, transition in transition_cases:
            with self.subTest(transition=name):
                run = create_verification_run(self.claim)
                VerificationRun.objects.filter(pk=run.pk).update(
                    abstention_reason=VerificationRun.AbstentionReason.OUT_OF_SCOPE
                )
                run.refresh_from_db()

                if name == "start":
                    run = start_verification_run(run)
                elif name == "cancel":
                    run = transition(run)
                else:
                    run = start_verification_run(run)
                    VerificationRun.objects.filter(pk=run.pk).update(
                        abstention_reason=VerificationRun.AbstentionReason.OUT_OF_SCOPE
                    )
                    run.refresh_from_db()
                    run = transition(run)

                self.assertIsNone(run.abstention_reason)
