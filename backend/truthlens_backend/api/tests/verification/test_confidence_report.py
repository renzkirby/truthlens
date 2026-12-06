"""Confidence source attribution and the detailed automated report contract."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from api.claim_matching import get_match_result
from api.models import Claim
from api.serializers import ClaimDeepAnalysisSerializer, ClaimSerializer
from api.tasks import _save_claim, _reuse_second_chance_ai_analysis
from api.verification.confidence_capture import (
    capture_origin, confidence_capture_scope, finalize_result_trace,
)
from api.verification.confidence_policy import (
    calibrate_verdict_confidence, enforce_decisive_evidence_support,
)
from api.verification.confidence_report import build_confidence_report
from api.verification.confidence_trace import reuse_snapshot, validate_snapshot


def _item(stance, quality, name, *, url=None):
    return SimpleNamespace(
        evidence_link_id=uuid4(), evidence_source_id=uuid4(),
        stance=stance, relevance_score=quality, directness_score=quality,
        url=url if url is not None else f"https://example.org/{name}",
        canonical_url=None,
    )


def _group(*items, canonical=True):
    return SimpleNamespace(
        identity_kind="CANONICAL_SOURCE" if canonical else "EVIDENCE_SOURCE",
        identity_id=uuid4() if canonical else items[0].evidence_source_id,
        evidence=tuple(items),
    )


def _result(verdict="FACT", score=96, **extra):
    return {
        "verdict": verdict, "confidence_score": score,
        "summary": "Example summary.", "reasoning": "Example reasoning.",
        **extra,
    }


def _capture(groups, verdict="FACT", score=96, downgrade=False, **extra):
    initial = _result(verdict, score, **extra)
    baseline = calibrate_verdict_confidence(initial, groups)
    if downgrade:
        baseline = enforce_decisive_evidence_support(baseline, groups)
    with confidence_capture_scope():
        capture_origin(initial, "PRIMARY_EVALUATOR", "PERSISTED_EVIDENCE")
        result = calibrate_verdict_confidence(initial, groups)
        if downgrade:
            result = enforce_decisive_evidence_support(result, groups)
        if result != baseline:
            raise AssertionError("Instrumentation changed the primary result")
        return finalize_result_trace(
            result, expected_score=result["confidence_score"],
            expected_verdict=result["verdict"],
        )


def _card(item):
    return {"url": item.url, "title": "Public source", "snippet": "Public excerpt",
            "provenance": "PERSISTED_EVIDENCE"}


def _report(snapshot, sources=()):
    return build_confidence_report(
        snapshot, expected_score=snapshot["final_score"],
        expected_verdict=snapshot["final_verdict"], sources=list(sources),
    )


class ConfidenceAttributionTests(SimpleTestCase):
    def test_distinct_identity_counts_once_and_strongest_item_is_selected(self):
        weaker = _item("SUPPORTS", 0.60, "weaker")
        stronger = _item("SUPPORTS", 0.95, "stronger")
        tied = _item("SUPPORTS", 0.95, "tied")
        other = _item("SUPPORTS", 0.85, "other")
        group = _group(weaker, stronger, tied)
        trace = _capture([group, _group(other, canonical=False)])
        self.assertEqual(trace["schema_version"], 2)
        self.assertEqual(trace["factors"]["contributing_source_count"], 2)
        self.assertAlmostEqual(trace["factors"]["average_quality"], 0.90)
        rows = trace["attribution"]
        self.assertEqual([row["evidence_link_id"] for row in rows],
                         [str(stronger.evidence_link_id), str(other.evidence_link_id)])
        self.assertEqual(rows[0]["identity_id"], str(group.identity_id))
        self.assertEqual(rows[1]["identity_id"], str(other.evidence_source_id))
        public = _report(trace, [_card(weaker), _card(other), _card(stronger), _card(tied)])
        self.assertEqual([row["source_index"] for row in public["source_attribution"]], [2, 1])
        self.assertAlmostEqual(public["average_evidence_quality"], 90)

    def test_fake_support_and_conflict_in_same_identity_have_different_roles(self):
        contradicts = _item("REFUTES", 0.91, "contradicts")
        supports = _item("SUPPORTS", 0.85, "supports")
        weak_conflict = _item("SUPPORTS", 0.55, "weak")
        trace = _capture([_group(contradicts, supports), _group(weak_conflict)], "FAKE")
        self.assertEqual(trace["final_score"], 75)
        self.assertEqual(trace["factors"]["contributing_source_count"], 1)
        public = _report(trace, [_card(supports), _card(contradicts), _card(weak_conflict)])
        self.assertEqual([r["source_index"] for r in public["source_attribution"]], [1, 0])
        self.assertEqual(public["source_attribution"][0]["relationship"], "Contradicts the claim")
        self.assertEqual(public["source_attribution"][1]["relationship"], "Conflicting evidence")
        self.assertEqual(public["source_attribution"][1]["conflict"], "Strong")
        self.assertFalse(public["source_attribution"][1]["contributes"])

    def test_moderate_conflict_does_not_include_background_or_low_quality_items(self):
        support = _item("SUPPORTS", 0.95, "support")
        conflict = _item("REFUTES", 0.60, "conflict")
        background = _item("CONTEXT", 0.99, "background")
        weak = _item("REFUTES", 0.59, "weak")
        trace = _capture([_group(support), _group(conflict), _group(background), _group(weak)])
        self.assertEqual(trace["final_score"], 85)
        self.assertEqual(len(trace["attribution"]), 2)
        public = _report(trace, [_card(x) for x in (background, conflict, support, weak)])
        self.assertEqual([r["source_index"] for r in public["source_attribution"]], [2, 1])
        self.assertEqual(public["source_attribution"][1]["conflict"], "Moderate")

    def test_contextual_basis_uses_only_selected_qualifying_basis_records(self):
        basis = _item("CONTEXT", 0.83, "basis")
        other = _item("SUPPORTS", 0.99, "unselected")
        trace = _capture([_group(basis, other)], "MISLEADING",
                         contextual_basis_kind="MISSING_CONTEXT",
                         contextual_basis_evidence_ids=[str(basis.evidence_link_id)])
        self.assertEqual(trace["attribution"][0]["evidence_link_id"], str(basis.evidence_link_id))
        public = _report(trace, [_card(other), _card(basis)])
        self.assertEqual(public["source_attribution"][0]["relationship"], "Establishes context")
        self.assertEqual(public["source_attribution"][0]["source_index"], 1)
        self.assertFalse(any(r["key"] == "consistency" for r in public["criteria"]))

    def test_incomplete_contextual_basis_does_not_retain_partial_selections(self):
        basis = _item("CONTEXT", 0.83, "basis")
        trace = _capture([_group(basis)], "SATIRE",
                         contextual_basis_kind="SATIRE_PROVENANCE",
                         contextual_basis_evidence_ids=[str(basis.evidence_link_id), str(uuid4())])
        self.assertEqual(trace["final_score"], 60)
        self.assertEqual(trace["attribution"], [])
        public = _report(trace, [_card(basis)])
        self.assertEqual(public["contributing_source_count"], 0)
        self.assertEqual(public["source_attribution"], [])

    def test_downgraded_verdict_never_publishes_abandoned_attribution(self):
        opposing = _item("REFUTES", 0.95, "opposing")
        trace = _capture([_group(opposing)], downgrade=True)
        self.assertEqual(trace["final_verdict"], "UNVERIFIED")
        self.assertEqual(len(trace["attribution"]), 1)
        report = _report(trace, [_card(opposing)])
        self.assertIsNone(report["source_attribution"])
        self.assertIsNone(report["contributing_source_count"])
        self.assertIsNone(report["average_evidence_quality"])

    def test_aggregate_only_v1_reports_remain_valid(self):
        item = _item("SUPPORTS", 0.90, "source")
        trace = _capture([_group(item)])
        trace.pop("attribution")
        trace["schema_version"] = 1
        report = _report(trace, [_card(item)])
        self.assertEqual(report["contributing_source_count"], 1)
        self.assertEqual(report["average_evidence_quality"], 90)
        self.assertIsNone(report["source_attribution"])
        self.assertIsNotNone(reuse_snapshot(trace, expected_score=90, expected_verdict="FACT"))

    def test_missing_metadata_falls_back_to_valid_aggregate_only(self):
        item = _item("SUPPORTS", 0.90, "source")
        del item.evidence_source_id
        trace = _capture([_group(item)])
        self.assertEqual(trace["schema_version"], 1)
        self.assertEqual(trace["factors"]["contributing_source_count"], 1)
        self.assertIsNone(_report(trace)["source_attribution"])

    def test_unmatched_sources_are_not_guessed_or_exposed(self):
        item = _item("SUPPORTS", 0.90, "private")
        trace = _capture([_group(item)])
        report = _report(trace, [
            "https://example.org/private",
            {"url": item.url, "title": "Legacy"},
            {"url": "https://example.org/other", "provenance": "PERSISTED_EVIDENCE"},
        ])
        self.assertIsNone(report["source_attribution"][0]["source_index"])
        for private in (item.url, str(item.evidence_link_id), str(item.evidence_source_id),
                        "PRIMARY_EVALUATOR", "origin_reason", "base_score", "schema_version"):
            self.assertNotIn(private, str(report))

    def test_url_unavailable_retains_count_without_source_link(self):
        item = _item("SUPPORTS", 0.90, "unsafe", url="https://user:password@example.org/private")
        trace = _capture([_group(item)])
        self.assertIsNone(trace["attribution"][0]["url"])
        report = _report(trace, [_card(item)])
        self.assertEqual(report["contributing_source_count"], 1)
        self.assertIsNone(report["source_attribution"][0]["source_index"])

    def test_two_identities_with_same_url_remain_two_counted_rows(self):
        first = _item("SUPPORTS", 0.90, "same")
        second = _item("SUPPORTS", 0.90, "same")
        trace = _capture([_group(first), _group(second)])
        public = _report(trace, [_card(first)])
        self.assertEqual(public["contributing_source_count"], 2)
        self.assertEqual([r["source_index"] for r in public["source_attribution"]], [0, 0])

    def test_malformed_attribution_fails_closed(self):
        first = _item("SUPPORTS", 0.95, "first")
        second = _item("SUPPORTS", 0.85, "second")
        trace = _capture([_group(first), _group(second)])
        changes = [
            lambda x: x["attribution"].pop(),
            lambda x: x["attribution"][0].update(identity_id="not-a-uuid"),
            lambda x: x["attribution"][0].update(quality=True),
            lambda x: x["attribution"][0].update(quality=0.80),
            lambda x: x["attribution"][0].update(stance="REFUTES"),
            lambda x: x["attribution"][0].update(url="javascript:alert(1)"),
            lambda x: x["attribution"][0].update(evidence_link_id=x["attribution"][1]["evidence_link_id"]),
            lambda x: x["attribution"][0].update(identity_id=x["attribution"][1]["identity_id"]),
            lambda x: x["attribution"][0].update(extra="private"),
        ]
        for index, change in enumerate(changes):
            with self.subTest(index=index):
                broken = deepcopy(trace)
                change(broken)
                self.assertIsNone(validate_snapshot(
                    broken, expected_score=trace["final_score"], expected_verdict="FACT",
                ))
                self.assertIsNone(_report(broken))

    def test_reuse_preserves_attribution_without_mutating_original(self):
        item = _item("SUPPORTS", 0.95, "source")
        trace = _capture([_group(item)])
        reused = reuse_snapshot(trace, expected_score=90, expected_verdict="FACT")
        self.assertTrue(reused["reused"])
        self.assertFalse(trace["reused"])
        self.assertEqual(_report(reused, [_card(item)]), _report(trace, [_card(item)]))
        reused["attribution"][0]["quality"] = 0.50
        self.assertEqual(trace["attribution"][0]["quality"], 0.95)

    def test_more_than_bounded_attribution_rows_retains_aggregates(self):
        groups = [_group(_item("SUPPORTS", 0.95, str(i))) for i in range(257)]
        trace = _capture(groups)
        self.assertEqual(trace["schema_version"], 1)
        self.assertEqual(trace["factors"]["contributing_source_count"], 257)
        self.assertIsNone(_report(trace)["source_attribution"])


class ConfidenceReportIntegrationTests(TestCase):
    def setUp(self):
        self.claim = Claim.objects.create(
            claim_type=Claim.ClaimType.TEXT, context_text="Example claim.",
            claimability_status=Claim.ClaimabilityStatus.CLAIMABLE,
            claim_fingerprint="confidence-report-test", claim_embedding=[0.0] * 384,
        )
        self.item = _item("SUPPORTS", 0.95, "source")
        with confidence_capture_scope():
            result = _result()
            capture_origin(result, "PRIMARY_EVALUATOR", "PERSISTED_EVIDENCE")
            result = calibrate_verdict_confidence(result, [_group(self.item)])
            _save_claim(self.claim.pk, result, "Live Web Search", self.claim.context_text, [_card(self.item)])
        self.claim.refresh_from_db()

    def test_deep_report_has_selected_public_measurements_and_compact_api_stays_unchanged(self):
        self.assertEqual(self.claim.confidence_breakdown["schema_version"], 2)
        serializer = ClaimDeepAnalysisSerializer(self.claim)
        data = serializer.data
        self.assertNotIn("confidence_breakdown", data)
        report = data["confidence_analysis"]
        self.assertEqual(report["assessment_verdict"], "FACT")
        self.assertEqual(report["confidence_score"], 90)
        self.assertEqual(report["source_attribution"][0]["source_index"], 0)
        self.assertNotIn("confidence_analysis", ClaimSerializer(self.claim).fields)
        compact = get_match_result(self.claim)
        self.assertNotIn("confidence_analysis", compact)
        self.assertEqual(set(compact["confidence_explanation"]),
                         {"scope", "criteria", "limitation", "caveat"})

    def test_report_endpoint_returns_attribution_and_reuse_keeps_source_indices(self):
        response = APIClient().get(reverse("claim_analysis", kwargs={"claim_id": self.claim.pk}))
        self.assertEqual(response.status_code, 200)
        report = response.json()["confidence_analysis"]
        self.assertEqual(report["source_attribution"][0]["source_index"], 0)
        other = Claim.objects.create()
        _reuse_second_chance_ai_analysis(self.claim, other.pk, schedule_classification=False)
        other.refresh_from_db()
        self.assertEqual(ClaimDeepAnalysisSerializer(other).data["confidence_analysis"], report)
        self.assertTrue(other.confidence_breakdown["reused"])

    def test_historical_or_stale_snapshot_does_not_generate_report(self):
        self.claim.confidence_breakdown = None
        self.claim.save(update_fields=["confidence_breakdown"])
        self.assertIsNone(ClaimDeepAnalysisSerializer(self.claim).data["confidence_analysis"])
