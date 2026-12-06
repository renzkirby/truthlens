"""Pure confidence-trace contract tests; no database or provider calls."""
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace

from django.test import SimpleTestCase

from api.verification.confidence_trace import (
    ConfidenceFactors, MAX_STEPS, reuse_snapshot, start_trace, validate_snapshot,
)


def _start(score=96, verdict="FACT"):
    return start_trace(scope="FACTUAL_VERDICT", origin="PRIMARY_EVALUATOR",
                       origin_reason="PERSISTED_EVIDENCE", verdict=verdict, score=score)


def _cap(trace, code, limit, after):
    return trace.record(code=code, kind="CAP", status="APPLIED", limit=limit,
                        after_score=after, after_verdict=trace.final_verdict)


def _example(*, support_passed=True):
    trace = _start().with_factors(ConfidenceFactors(
        evidence_basis="VERDICT_ALIGNED", evaluated_verdict="FACT",
        contributing_source_count=2, average_quality=0.83, conflict_level="NONE",
        contextual_basis_status="NOT_APPLICABLE",
    ))
    trace = _cap(trace, "ABSOLUTE_AI_LIMIT", 99, 96)
    trace = _cap(trace, "SOURCE_IDENTITY_LIMIT", 95, 95)
    trace = _cap(trace, "EVIDENCE_QUALITY_LIMIT", 93, 93)
    if support_passed:
        trace = trace.record(code="DECISIVE_SUPPORT", kind="GUARD", status="PASSED",
                             after_score=93, after_verdict="FACT")
    return trace


class ConfidenceTraceTests(SimpleTestCase):
    def test_example_preserves_observed_values(self):
        trace = _example()
        result = trace.snapshot(expected_score=93, expected_verdict="FACT")
        self.assertIsNotNone(result)
        self.assertEqual(result["base_score"], 96)
        self.assertEqual(result["final_score"], 93)
        self.assertEqual(result["factors"]["average_quality"], 0.83)
        self.assertEqual([step["after_score"] for step in result["steps"]],
                         [96, 95, 93, 93])

    def test_immutable_branching_and_fresh_snapshot(self):
        base = _start()
        capped = _cap(base, "ABSOLUTE_AI_LIMIT", 99, 96)
        self.assertEqual(base.steps, ())
        with self.assertRaises(FrozenInstanceError):
            base.base_score = 10
        example = _example()
        snapshot = example.snapshot(expected_score=93, expected_verdict="FACT")
        snapshot["steps"][0]["after_score"] = 0
        self.assertEqual(example.snapshot(expected_score=93,
                                             expected_verdict="FACT")["steps"][0]["after_score"], 96)
        self.assertEqual(capped.final_score, 96)

    def test_origin_validation_and_fixed_rule_scores(self):
        for reason, score in (("SATIRE_TEXT_IMAGE_SHORTCUT", 99),
                              ("SATIRE_URL_SHORTCUT", 95),
                              ("SATIRE_PROVENANCE_AUDIT", 95)):
            with self.subTest(reason=reason):
                trace = start_trace(scope="FACTUAL_VERDICT", origin="RULE_ASSIGNED",
                                    origin_reason=reason, verdict="SATIRE", score=score)
                self.assertIsNotNone(trace.snapshot(expected_score=score,
                                                    expected_verdict="SATIRE"))
                with self.assertRaises(ValueError):
                    start_trace(scope="FACTUAL_VERDICT", origin="RULE_ASSIGNED",
                                origin_reason=reason, verdict="SATIRE", score=80)

    def test_forensic_scope_does_not_imply_evidence_assessment(self):
        trace = start_trace(scope="IMAGE_FORENSIC", origin="FORENSIC_MODEL",
                            origin_reason="IMAGE_FORENSIC_MODEL",
                            verdict="MISLEADING", score=100)
        self.assertIsNone(trace.snapshot(expected_score=100, expected_verdict="MISLEADING"))
        trace = _cap(trace, "PERSISTENCE_AI_LIMIT", 99, 99)
        result = trace.snapshot(expected_score=99, expected_verdict="MISLEADING")
        self.assertEqual(result["factors"]["evidence_basis"], "NOT_ASSESSED")
        self.assertIsNone(result["factors"]["conflict_level"])
        with self.assertRaises(ValueError):
            trace.with_factors(ConfidenceFactors(
                evidence_basis="CONTEXTUAL", evaluated_verdict="MISLEADING",
                contributing_source_count=1, average_quality=0.9,
                contextual_basis_kind="PARTIAL_TRUTH", contextual_basis_status="VALID",
            ))

    def test_fallback_zero_is_not_a_model_estimate(self):
        trace = start_trace(scope="FACTUAL_VERDICT", origin="FALLBACK_ZERO",
                            origin_reason="NO_PERSISTED_EVIDENCE",
                            verdict="UNVERIFIED", score=0)
        result = trace.snapshot(expected_score=0, expected_verdict="UNVERIFIED")
        self.assertEqual(result["origin"], "FALLBACK_ZERO")
        self.assertIsNone(result["factors"]["contributing_source_count"])

    def test_fractional_normalized_score_not_scaled_again(self):
        trace = _start(score=0.75)
        result = trace.snapshot(expected_score=0.75, expected_verdict="FACT")
        self.assertEqual(result["base_score"], 0.75)

    def test_guard_downgrade_retains_preceding_factor_verdict(self):
        trace = _example(support_passed=False).record(
            code="DECISIVE_SUPPORT", kind="GUARD", status="DOWNGRADED",
            limit=49, after_score=49, after_verdict="UNVERIFIED",
        )
        result = trace.snapshot(expected_score=49, expected_verdict="UNVERIFIED")
        self.assertEqual(result["factors"]["evaluated_verdict"], "FACT")
        self.assertEqual(result["final_verdict"], "UNVERIFIED")
        self.assertIsNone(trace.snapshot(expected_score=93, expected_verdict="FACT"))

    def test_noneditable_zero_and_already_unverified_incomplete_assertion(self):
        for verdict in ("FACT", "UNVERIFIED"):
            with self.subTest(verdict=verdict):
                trace = _start(score=40, verdict=verdict).record(
                    code="FALLBACK_ASSERTION_INCOMPLETE", kind="SET",
                    status="DOWNGRADED", after_score=0, after_verdict="UNVERIFIED",
                )
                self.assertIsNotNone(trace.snapshot(expected_score=0,
                                                    expected_verdict="UNVERIFIED"))

    def test_unavailable_assessment_is_not_passed(self):
        trace = _start(score=60).record(
            code="DECISIVE_SUPPORT", kind="GUARD", status="ASSESSMENT_UNAVAILABLE",
            after_score=60, after_verdict="FACT",
        )
        result = trace.snapshot(expected_score=60, expected_verdict="FACT")
        self.assertEqual(result["steps"][0]["status"], "ASSESSMENT_UNAVAILABLE")

    def test_contextual_valid_and_incomplete_metrics(self):
        for complete in (True, False):
            with self.subTest(complete=complete):
                trace = _start(verdict="MISLEADING").with_factors(ConfidenceFactors(
                    evidence_basis="CONTEXTUAL", evaluated_verdict="MISLEADING",
                    contributing_source_count=1 if complete else 0,
                    average_quality=0.95 if complete else None,
                    contextual_basis_kind="PARTIAL_TRUTH",
                    contextual_basis_status="VALID" if complete else "INCOMPLETE",
                ))
                trace = _cap(trace, "ABSOLUTE_AI_LIMIT", 99, 96)
                if complete:
                    trace = _cap(trace, "SOURCE_IDENTITY_LIMIT", 90, 90)
                    trace = _cap(trace, "EVIDENCE_QUALITY_LIMIT", 97, 90)
                else:
                    trace = _cap(trace, "CONTEXTUAL_BASIS_LIMIT", 60, 60)
                result = trace.snapshot(expected_score=trace.final_score,
                                        expected_verdict="MISLEADING")
                self.assertIsNotNone(result)
                self.assertIsNone(result["factors"]["conflict_level"])

    def test_quality_thresholds_and_conflict_limits(self):
        for quality, limit in ((0.50, 70), (0.5999, 70), (0.60, 85),
                               (0.7499, 85), (0.75, 93), (0.8999, 93), (0.90, 97)):
            for conflict, conflict_limit in (("NONE", None), ("MODERATE", 85),
                                             ("STRONG", 75)):
                with self.subTest(quality=quality, conflict=conflict):
                    trace = _start(score=100).with_factors(ConfidenceFactors(
                        evidence_basis="VERDICT_ALIGNED", evaluated_verdict="FACT",
                        contributing_source_count=3, average_quality=quality,
                        conflict_level=conflict, contextual_basis_status="NOT_APPLICABLE",
                    ))
                    trace = _cap(trace, "ABSOLUTE_AI_LIMIT", 99, 99)
                    trace = _cap(trace, "SOURCE_IDENTITY_LIMIT", 97, 97)
                    trace = _cap(trace, "EVIDENCE_QUALITY_LIMIT", limit, limit)
                    if conflict_limit is not None:
                        trace = _cap(trace, "CONFLICT_LIMIT", conflict_limit,
                                     min(limit, conflict_limit))
                    self.assertIsNotNone(trace.snapshot(expected_score=trace.final_score,
                                                        expected_verdict="FACT"))

    def test_zero_contributing_sources_have_null_quality(self):
        trace = _start().with_factors(ConfidenceFactors(
            evidence_basis="VERDICT_ALIGNED", evaluated_verdict="FACT",
            contributing_source_count=0, conflict_level="NONE",
            contextual_basis_status="NOT_APPLICABLE",
        ))
        trace = _cap(trace, "ABSOLUTE_AI_LIMIT", 99, 96)
        trace = _cap(trace, "SOURCE_IDENTITY_LIMIT", 60, 60)
        trace = _cap(trace, "EVIDENCE_QUALITY_LIMIT", 60, 60)
        self.assertIsNotNone(trace.snapshot(expected_score=60, expected_verdict="FACT"))

    def test_upstream_85_limit_and_secondary_origin(self):
        trace = start_trace(scope="FACTUAL_VERDICT", origin="SECONDARY_EVALUATOR",
                            origin_reason="MISLEADING_MATERIALITY_AUDIT",
                            verdict="MISLEADING", score=91)
        trace = _cap(trace, "MISLEADING_MATERIALITY_FALLBACK_LIMIT", 85, 85)
        self.assertEqual(trace.snapshot(expected_score=85,
                                        expected_verdict="MISLEADING")["base_score"], 91)

    def test_invalid_numbers_and_origin_codes(self):
        for value in (True, "95", None, float("nan"), float("inf"), -1, 101, 10**1000):
            with self.subTest(value_type=type(value).__name__):
                with self.assertRaises(ValueError):
                    _start(score=value)
        with self.assertRaises(ValueError):
            start_trace(scope="FACTUAL_VERDICT", origin="PRIMARY_EVALUATOR",
                        origin_reason="provider supplied text", verdict="FACT", score=90)

    def test_nonbinding_cap_cannot_claim_reduction_or_raise_score(self):
        for after in (95, 97, 100):
            with self.subTest(after=after):
                with self.assertRaises(ValueError):
                    _cap(_start(), "ABSOLUTE_AI_LIMIT", 99, after)
        with self.assertRaises(ValueError):
            _cap(_start(), "SOURCE_IDENTITY_LIMIT", 94, 94)

    def test_final_score_and_verdict_must_match_current_result(self):
        raw = _example().snapshot(expected_score=93, expected_verdict="FACT")
        for score, verdict in ((92, "FACT"), (93, "FAKE"), (None, "FACT"),
                               (True, "FACT"), (93, None)):
            self.assertIsNone(validate_snapshot(raw, expected_score=score,
                                                expected_verdict=verdict))
        self.assertIsNone(validate_snapshot(None, expected_score=93, expected_verdict="FACT"))

    def test_malformed_and_unknown_data_fail_closed(self):
        raw = _example().snapshot(expected_score=93, expected_verdict="FACT")
        mutations = [
            lambda x: x.update(schema_version=2),
            lambda x: x.update(schema_version=True),
            lambda x: x.update(policy_version="unknown"),
            lambda x: x.update(reused=1),
            lambda x: x.update(origin=[]),
            lambda x: x.update(base_score=float("nan")),
            lambda x: x.update(private_evidence_id="secret"),
            lambda x: x["factors"].update(average_quality=True),
            lambda x: x["factors"].update(contributing_source_count=1),
            lambda x: x["factors"].update(conflict_level="STRONG"),
            lambda x: x["factors"].update(extra="secret"),
            lambda x: x["steps"][0].update(code=[]),
            lambda x: x["steps"][0].update(before_score=95),
            lambda x: x["steps"][0].update(after_score=97),
            lambda x: x["steps"][0].update(provider_response="secret"),
            lambda x: x["steps"].pop(1),
            lambda x: x["steps"].reverse(),
            lambda x: x.update(steps=x["steps"] * MAX_STEPS),
        ]
        for index, mutate in enumerate(mutations):
            with self.subTest(index=index):
                broken = deepcopy(raw)
                mutate(broken)
                self.assertIsNone(validate_snapshot(broken, expected_score=93,
                                                    expected_verdict="FACT"))

    def test_missing_or_inconsistent_calibration_is_rejected(self):
        trace = _start().with_factors(ConfidenceFactors(
            evidence_basis="VERDICT_ALIGNED", evaluated_verdict="FACT",
            contributing_source_count=2, average_quality=0.83,
            conflict_level="NONE", contextual_basis_status="NOT_APPLICABLE",
        ))
        self.assertIsNone(trace.snapshot(expected_score=96, expected_verdict="FACT"))
        trace = _cap(trace, "ABSOLUTE_AI_LIMIT", 99, 96)
        trace = _cap(trace, "SOURCE_IDENTITY_LIMIT", 90, 90)
        trace = _cap(trace, "EVIDENCE_QUALITY_LIMIT", 93, 90)
        self.assertIsNone(trace.snapshot(expected_score=90, expected_verdict="FACT"))

    def test_step_count_is_bounded(self):
        trace = _cap(_start(), "ABSOLUTE_AI_LIMIT", 99, 96)
        oversized = replace(trace, steps=trace.steps * MAX_STEPS)
        with self.assertRaises(ValueError):
            _cap(oversized, "PERSISTENCE_AI_LIMIT", 99, 96)
        self.assertIsNone(replace(oversized, steps=trace.steps * (MAX_STEPS + 1))
                          .snapshot(expected_score=96, expected_verdict="FACT"))

    def test_duplicate_decisions_rejected(self):
        trace = _example()
        with self.assertRaises(ValueError):
            trace.record(code="DECISIVE_SUPPORT", kind="GUARD", status="DOWNGRADED",
                         limit=49, after_score=49, after_verdict="UNVERIFIED")
        raw = trace.snapshot(expected_score=93, expected_verdict="FACT")
        raw["steps"].append(deepcopy(raw["steps"][-1]))
        self.assertIsNone(validate_snapshot(raw, expected_score=93, expected_verdict="FACT"))

    def test_calibration_order_and_absolute_limit_required(self):
        trace = _example(support_passed=False)
        raw = trace.snapshot(expected_score=93, expected_verdict="FACT")
        raw["steps"].pop(0)  # nonbinding absolute cap, chain still valid
        self.assertIsNone(validate_snapshot(raw, expected_score=93, expected_verdict="FACT"))
        reordered = _start().with_factors(trace.factors)
        reordered = _cap(reordered, "ABSOLUTE_AI_LIMIT", 99, 96)
        reordered = _cap(reordered, "EVIDENCE_QUALITY_LIMIT", 93, 93)
        reordered = _cap(reordered, "SOURCE_IDENTITY_LIMIT", 95, 93)
        self.assertIsNone(reordered.snapshot(expected_score=93, expected_verdict="FACT"))

    def test_reuse_is_detached_and_preserves_origin(self):
        original = _example().snapshot(expected_score=93, expected_verdict="FACT")
        copy = reuse_snapshot(original, expected_score=93, expected_verdict="FACT")
        self.assertTrue(copy["reused"])
        self.assertFalse(original["reused"])
        self.assertEqual(copy["origin"], original["origin"])
        copy["factors"]["average_quality"] = 0
        self.assertEqual(original["factors"]["average_quality"], 0.83)
        self.assertIsNone(reuse_snapshot(original, expected_score=92, expected_verdict="FACT"))
        self.assertIsNone(reuse_snapshot(None, expected_score=93, expected_verdict="FACT"))
