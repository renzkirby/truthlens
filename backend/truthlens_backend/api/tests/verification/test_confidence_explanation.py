"""Tests for the private confidence snapshot and plain-language API boundary."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.core.cache import cache
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from api.claim_matching import get_match_result
from api.models import Claim, VerificationRun
from api.serializers import ClaimMatchSerializer, ClaimSerializer, ClaimDeepAnalysisSerializer
from api.tasks import _save_claim, _reuse_second_chance_ai_analysis
from api.verification.confidence_capture import (
    capture_origin, confidence_capture_scope, finalize_result_trace,
)
from api.verification.confidence_explanation import build_confidence_explanation
from api.verification.confidence_policy import (
    calibrate_verdict_confidence, enforce_decisive_evidence_support,
)


def _group(stance, quality=0.83):
    return SimpleNamespace(evidence=(SimpleNamespace(
        stance=stance, relevance_score=quality, directness_score=quality,
        evidence_link_id=str(uuid4()),
    ),))


def _analysis(verdict="FACT", score=96):
    return {
        "verdict": verdict, "confidence_score": score, "summary": "Summary.",
        "reasoning": "Reasoning.", "score_context": "Assessment.",
    }


def _trace(verdict="FACT", score=96, groups=None, downgrade=False):
    if groups is None:
        groups = [_group("REFUTES" if verdict == "FAKE" else "SUPPORTS") for _ in range(2)]
    with confidence_capture_scope():
        result = capture_origin(_analysis(verdict, score), "PRIMARY_EVALUATOR", "PERSISTED_EVIDENCE")
        result = calibrate_verdict_confidence(result, groups)
        if downgrade:
            result = enforce_decisive_evidence_support(result, groups)
        return finalize_result_trace(
            result, expected_score=result["confidence_score"], expected_verdict=result["verdict"],
        )


def _public(snapshot):
    return build_confidence_explanation(
        snapshot, expected_score=snapshot["final_score"],
        expected_verdict=snapshot["final_verdict"],
    )


class ConfidenceExplanationTests(SimpleTestCase):
    def test_three_plain_language_criteria_and_no_internal_fields(self):
        trace = _trace()
        result = _public(trace)
        self.assertEqual(set(result), {"scope", "criteria", "limitation", "caveat"})
        self.assertEqual([c["key"] for c in result["criteria"]], ["sources", "quality", "consistency"])
        self.assertEqual(result["criteria"][1]["status"], "Strong")
        self.assertIn("2 distinct sources", result["criteria"][0]["description"])
        self.assertIn("not necessarily independent", result["criteria"][0]["description"])
        self.assertIn("relevance and directness", result["limitation"])
        for criterion in result["criteria"]:
            self.assertEqual(set(criterion), {"key", "title", "status", "description"})
        for internal in ("PRIMARY_EVALUATOR", "PERSISTED_EVIDENCE", "base_score",
                         "policy_version", "steps", "origin_reason", "schema_version"):
            self.assertNotIn(internal, str(result))

    def test_fake_explanation_refers_to_contradiction(self):
        result = _public(_trace("FAKE"))
        self.assertIn("contradicting the claim", result["criteria"][0]["description"])

    def test_conflict_is_not_presented_as_agreement(self):
        trace = _trace(groups=[_group("SUPPORTS", 0.95), _group("SUPPORTS", 0.95),
                               _group("REFUTES", 0.95)])
        result = _public(trace)
        self.assertEqual(trace["final_score"], 75)
        self.assertEqual(result["criteria"][2]["status"], "Strong conflict")
        self.assertIn("Conflicting evidence", result["limitation"])

    def test_lower_score_does_not_blame_nonbinding_ceiling(self):
        result = _public(_trace(score=65))
        self.assertIn("No single recorded evidence limit", result["limitation"])
        self.assertNotIn("limit confidence", result["limitation"])

    def test_no_support_is_not_consistency(self):
        result = _public(_trace(groups=[]))
        self.assertEqual(result["criteria"][0]["status"], "Insufficient")
        self.assertEqual(result["criteria"][1]["status"], "Insufficient")
        self.assertEqual(result["criteria"][2]["status"], "Not established")

    def test_downgrade_uses_sufficiency_not_abandoned_verdict_factors(self):
        result = _public(_trace(groups=[_group("REFUTES")], downgrade=True))
        self.assertEqual([c["key"] for c in result["criteria"]], ["sufficiency"])
        self.assertIn("does not directly support", result["criteria"][0]["description"])
        self.assertIn("does not mean a claim is false", result["limitation"])

    def test_contextual_does_not_invent_conflict_assessment(self):
        with confidence_capture_scope():
            groups = [_group("CONTEXT")]
            result = _analysis("MISLEADING", 96)
            result.update(contextual_basis_kind="MISSING_CONTEXT",
                          contextual_basis_evidence_ids=[groups[0].evidence[0].evidence_link_id])
            capture_origin(result, "PRIMARY_EVALUATOR", "PERSISTED_EVIDENCE")
            result = calibrate_verdict_confidence(result, groups)
            snapshot = finalize_result_trace(result, expected_score=result["confidence_score"],
                                             expected_verdict="MISLEADING")
        public = _public(snapshot)
        self.assertEqual([c["key"] for c in public["criteria"]], ["sources", "quality", "context"])
        self.assertIn("missing information", public["criteria"][-1]["description"])

    def test_special_paths_have_separate_criteria(self):
        cases = [
            ("SATIRE", 95, "RULE_ASSIGNED", "SATIRE_URL_SHORTCUT", "FACTUAL_VERDICT", "context"),
            ("MISLEADING", 98, "FORENSIC_MODEL", "IMAGE_FORENSIC_MODEL", "IMAGE_FORENSIC", "image"),
            ("UNVERIFIED", 0, "FALLBACK_ZERO", "MEDIA_RETRIEVAL_FAILED", "FACTUAL_VERDICT", "sufficiency"),
            ("FACT", 90, "PRIMARY_EVALUATOR", "LEGACY_GFC", "FACTUAL_VERDICT", "assessment"),
        ]
        for verdict, score, origin, reason, scope, key in cases:
            with self.subTest(reason=reason), confidence_capture_scope():
                result = capture_origin(_analysis(verdict, score), origin, reason, scope=scope)
                snapshot = finalize_result_trace(result, expected_score=score, expected_verdict=verdict)
                public = _public(snapshot)
                self.assertEqual([c["key"] for c in public["criteria"]], [key])
                self.assertEqual(public["scope"], "image" if key == "image" else "claim")

    def test_unknown_malformed_historical_and_mismatched_snapshots(self):
        snapshot = _trace()
        broken = deepcopy(snapshot)
        broken["provider_message"] = "Private"
        for raw in (None, {}, broken, dict(snapshot, schema_version=99)):
            self.assertIsNone(build_confidence_explanation(raw, expected_score=93, expected_verdict="FACT"))
        self.assertIsNone(build_confidence_explanation(snapshot, expected_score=92, expected_verdict="FACT"))
        self.assertIsNone(build_confidence_explanation(snapshot, expected_score=93, expected_verdict="FAKE"))


class ConfidenceSnapshotIntegrationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.claim = Claim.objects.create(
            claim_type=Claim.ClaimType.TEXT,
            context_text="The example claim is factual.",
            claimability_status=Claim.ClaimabilityStatus.CLAIMABLE,
            claim_fingerprint="confidence-test",
            claim_embedding=[0.0] * 384,
        )

    def _save(self):
        with confidence_capture_scope():
            result = capture_origin(_analysis(), "PRIMARY_EVALUATOR", "PERSISTED_EVIDENCE")
            result = calibrate_verdict_confidence(result, [_group("SUPPORTS"), _group("SUPPORTS")])
            _save_claim(self.claim.pk, result, "Live Web Search", self.claim.context_text)
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.consensus_score, 93)
        self.assertIsNotNone(self.claim.confidence_breakdown)

    def _poll(self):
        response = APIClient().get(reverse("claim_status", kwargs={"claim_id": self.claim.pk}))
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_new_result_stores_trace_and_cache_polling_agree(self):
        self._save()
        payload = get_match_result(self.claim)
        self.assertEqual(payload["confidence_explanation"], self._poll()["confidence_explanation"])
        self.assertNotIn("confidence_breakdown", payload)
        self.assertNotIn("confidence_breakdown", self._poll())
        serializer = ClaimMatchSerializer(data=payload)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["confidence_explanation"],
                         payload["confidence_explanation"])

    def test_new_untraced_same_score_clears_previous_trace(self):
        self._save()
        _save_claim(self.claim.pk, _analysis(score=93), "Live Web Search", self.claim.context_text)
        self.claim.refresh_from_db()
        self.assertIsNone(self.claim.confidence_breakdown)
        self.assertNotIn("confidence_explanation", get_match_result(self.claim))

    def test_reuse_copies_valid_trace_and_clears_missing_trace(self):
        self._save()
        other = Claim.objects.create(claim_type=Claim.ClaimType.TEXT)
        _reuse_second_chance_ai_analysis(self.claim, other.pk, schedule_classification=False)
        other.refresh_from_db()
        self.assertTrue(other.confidence_breakdown["reused"])
        self.assertFalse(self.claim.confidence_breakdown["reused"])
        self.assertEqual(get_match_result(other)["confidence_explanation"],
                         get_match_result(self.claim)["confidence_explanation"])
        self.claim.confidence_breakdown = None
        self.claim.save(update_fields=["confidence_breakdown"])
        _reuse_second_chance_ai_analysis(self.claim, other.pk, schedule_classification=False)
        other.refresh_from_db()
        self.assertIsNone(other.confidence_breakdown)

    def test_stale_trace_is_not_reused_or_exposed(self):
        self._save()
        self.claim.consensus_score = 91
        self.claim.save(update_fields=["consensus_score"])
        self.assertNotIn("confidence_explanation", get_match_result(self.claim))
        other = Claim.objects.create()
        _reuse_second_chance_ai_analysis(self.claim, other.pk, schedule_classification=False)
        other.refresh_from_db()
        self.assertIsNone(other.confidence_breakdown)

    def test_historical_and_pending_responses_unchanged(self):
        self.assertNotIn("confidence_explanation", self._poll())
        _save_claim(self.claim.pk, _analysis(score=80), "Live Web Search", self.claim.context_text)
        self.assertNotIn("confidence_explanation", self._poll())

    def test_cancelled_run_does_not_expose_late_result(self):
        self._save()
        VerificationRun.objects.create(claim=self.claim, status=VerificationRun.Status.CANCELLED)
        self.assertNotIn("confidence_explanation", self._poll())

    def test_attributable_human_verdict_suppresses_ai_explanation(self):
        self._save()
        with patch("api.claim_matching.get_claim_adjudication_provenance", return_value={
            "verdict": "FACT", "is_attributable": True, "decision": None,
        }):
            result = get_match_result(self.claim)
        self.assertEqual(result["resolution_source"], "ADJUDICATION")
        self.assertNotIn("confidence_explanation", result)

    def test_published_result_suppresses_ai_explanation_even_when_verdict_matches(self):
        self._save()
        publication = SimpleNamespace(verdict="FACT", summary="Published summary.")
        matched = SimpleNamespace(fact_check=publication, match_method="EXACT_CANONICAL")
        with patch("api.claim_matching.get_published_fact_check_resolution_for_claim",
                   return_value=matched), patch(
                       "api.claim_matching.build_published_fact_check_payload",
                       return_value={"sources": []},
                   ):
            result = get_match_result(self.claim)
        self.assertEqual(result["resolution_source"], "OFFICIAL_FACT_CHECK")
        self.assertNotIn("confidence_explanation", result)

    def test_existing_general_serializers_do_not_expose_private_trace(self):
        self._save()
        for serializer in (ClaimSerializer, ClaimDeepAnalysisSerializer):
            self.assertNotIn("confidence_breakdown", serializer(self.claim).fields)

    def test_result_projection_requires_no_extra_database_queries(self):
        self._save()
        with CaptureQueriesContext(connection) as traced:
            result = get_match_result(self.claim)
        self.assertIn("confidence_explanation", result)
        self.claim.confidence_breakdown = None
        with CaptureQueriesContext(connection) as historical:
            result = get_match_result(self.claim)
        self.assertNotIn("confidence_explanation", result)
        self.assertEqual(len(traced), len(historical))
