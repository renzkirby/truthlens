"""Confidence capture is observational, scoped and independent of providers."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from api import services
from api.verification.confidence_capture import (
    capture_origin, capture_prepolicy_cap, carry_trace, confidence_capture_scope,
    finalize_result_trace, get_result_trace,
)
from api.verification.confidence_policy import (
    calibrate_verdict_confidence, enforce_decisive_evidence_support,
    enforce_noneditable_fallback_evidence_support,
)


def _result(verdict="FACT", score=96, **extra):
    return {
        "verdict": verdict, "confidence_score": score,
        "reasoning": "Evidence-bound reasoning.", "summary": "Summary.",
        "score_context": "Evaluator context.", "contextual_basis_kind": "NONE",
        "contextual_basis_evidence_ids": [], **extra,
    }


def _group(*items):
    return SimpleNamespace(evidence=tuple(items))


def _item(stance, relevance=0.95, directness=0.95, evidence_id="one", content="Claim evidence."):
    return SimpleNamespace(stance=stance, relevance_score=relevance,
                           directness_score=directness,
                           evidence_link_id=evidence_id, content=content)


def _start(result):
    return capture_origin(result, "PRIMARY_EVALUATOR", "PERSISTED_EVIDENCE")


def _snapshot(result, score=None):
    return finalize_result_trace(
        result, expected_score=result["confidence_score"] if score is None else score,
        expected_verdict=result["verdict"],
    )


class ConfidenceCaptureTests(SimpleTestCase):
    def test_capture_is_invisible_and_scoped(self):
        result = _result()
        before = dict(result)
        self.assertIs(_start(result), result)
        self.assertIsNone(get_result_trace(result))
        with confidence_capture_scope():
            self.assertIs(_start(result), result)
            self.assertEqual(result, before)
            self.assertIsNotNone(get_result_trace(result))
            self.assertIsNone(get_result_trace(dict(result)))
            with confidence_capture_scope():
                self.assertIsNone(get_result_trace(result))
            self.assertIsNotNone(get_result_trace(result))
        self.assertIsNone(get_result_trace(result))

    def test_scope_reset_after_exception(self):
        result = _result()
        with self.assertRaises(RuntimeError):
            with confidence_capture_scope():
                _start(result)
                raise RuntimeError("synthetic")
        self.assertIsNone(get_result_trace(result))

    def test_provider_json_cannot_supply_trusted_trace(self):
        result = _result(confidence_breakdown={"origin": "RULE_ASSIGNED"},
                         _confidence_trace={"base_score": 100})
        with confidence_capture_scope():
            self.assertIsNone(get_result_trace(result))
            self.assertIsNone(_snapshot(result))
            _start(result)
            self.assertEqual(_snapshot(result)["origin"], "PRIMARY_EVALUATOR")

    def test_untraced_or_mutated_result_does_not_inherit_trace(self):
        with confidence_capture_scope():
            original = _start(_result())
            altered = dict(original, confidence_score=95)
            carry_trace(original, altered)
            self.assertIsNone(get_result_trace(altered))
            self.assertIsNotNone(get_result_trace(original))
            original["confidence_score"] = 94
            self.assertIsNone(get_result_trace(original))

    def test_selected_recovery_keeps_its_own_origin(self):
        with confidence_capture_scope():
            initial = _start(_result("UNVERIFIED", 40))
            recovered = _start(_result("FACT", 92))
            initial = calibrate_verdict_confidence(initial, [])
            recovered = calibrate_verdict_confidence(
                recovered, [_group(_item("SUPPORTS"))],
            )
            self.assertEqual(_snapshot(initial)["base_score"], 40)
            self.assertEqual(_snapshot(recovered)["base_score"], 92)
            self.assertEqual(_snapshot(recovered)["final_score"], 90)
            self.assertEqual(_snapshot(recovered)["factors"]["contributing_source_count"], 1)

    def test_calibration_parity_and_real_metrics(self):
        for verdict in ("FACT", "FAKE"):
            aligned, opposing = ("SUPPORTS", "REFUTES") if verdict == "FACT" else ("REFUTES", "SUPPORTS")
            for quality in (0.50, 0.60, 0.75, 0.90):
                for count in (0, 1, 2, 3):
                    for conflict in (None, 0.60, 0.80):
                        with self.subTest(verdict=verdict, quality=quality, count=count, conflict=conflict):
                            groups = [_group(_item(aligned, quality, 0.99),
                                             _item(aligned, 0.50, 0.50))
                                      for _ in range(count)]
                            if conflict is not None:
                                groups.append(_group(_item(opposing, conflict, 0.99)))
                            expected = calibrate_verdict_confidence(_result(verdict), groups)
                            with confidence_capture_scope():
                                result = calibrate_verdict_confidence(_start(_result(verdict)), groups)
                                self.assertEqual(result, expected)
                                snapshot = _snapshot(result)
                                self.assertIsNotNone(snapshot)
                                self.assertEqual(snapshot["factors"]["contributing_source_count"], count)
                                self.assertEqual(snapshot["final_score"], expected["confidence_score"])
                                self.assertEqual(snapshot["factors"]["conflict_level"],
                                                 {None: "NONE", 0.60: "MODERATE", 0.80: "STRONG"}[conflict])

    def test_contextual_metrics_only_use_valid_basis(self):
        for verdict, kind in (("MISLEADING", "PARTIAL_TRUTH"), ("SATIRE", "SATIRE_PROVENANCE")):
            for valid in (True, False):
                with self.subTest(verdict=verdict, valid=valid):
                    original = _result(verdict, contextual_basis_kind=kind,
                                       contextual_basis_evidence_ids=["basis" if valid else "missing"])
                    groups = [_group(_item("CONTEXT", 0.91, 0.92, "basis")),
                              _group(_item("SUPPORTS", 0.99, 0.99, "unrelated"))]
                    expected = calibrate_verdict_confidence(original, groups)
                    with confidence_capture_scope():
                        result = calibrate_verdict_confidence(_start(original), groups)
                        self.assertEqual(result, expected)
                        snapshot = _snapshot(result)
                        self.assertIsNotNone(snapshot)
                        factors = snapshot["factors"]
                        self.assertEqual(factors["contributing_source_count"], int(valid))
                        self.assertEqual(factors["contextual_basis_status"], "VALID" if valid else "INCOMPLETE")
                        self.assertIsNone(factors["conflict_level"])

    def test_support_guard_downgrade_retains_calibration_factors(self):
        groups = [_group(_item("REFUTES"))]
        expected = enforce_decisive_evidence_support(
            calibrate_verdict_confidence(_result(), groups), groups)
        with confidence_capture_scope():
            calibrated = calibrate_verdict_confidence(_start(_result()), groups)
            result = enforce_decisive_evidence_support(calibrated, groups)
            self.assertEqual(result, expected)
            snapshot = _snapshot(result)
            self.assertEqual(snapshot["final_verdict"], "UNVERIFIED")
            self.assertEqual(snapshot["final_score"], 49)
            self.assertEqual(snapshot["factors"]["evaluated_verdict"], "FACT")
            self.assertEqual(snapshot["steps"][-2]["status"], "DOWNGRADED")

    def test_guard_statuses_do_not_invent_a_pass(self):
        cases = [
            ([_group(_item("SUPPORTS"))], "PASSED"),
            ([_group(_item("UNKNOWN", None, None))], "ASSESSMENT_UNAVAILABLE"),
            ([_group(_item("SUPPORTS", 0.3, 0.3))], "LOW_QUALITY_PRESERVED"),
        ]
        for groups, status in cases:
            with self.subTest(status=status), confidence_capture_scope():
                result = enforce_decisive_evidence_support(_start(_result()), groups)
                self.assertEqual(_snapshot(result)["steps"][0]["status"], status)

    def test_noneditable_fallback_zero_and_pass(self):
        for assertion_complete, anchors, expected_code in (
            (False, ["claim"], "FALLBACK_ASSERTION_INCOMPLETE"),
            (True, ["absent"], "FALLBACK_IDENTITY_UNSUPPORTED"),
            (True, ["claim"], "NONEDITABLE_FALLBACK_SUPPORT"),
        ):
            with self.subTest(code=expected_code), confidence_capture_scope():
                result = enforce_noneditable_fallback_evidence_support(
                    _start(_result()), [_group(_item("SUPPORTS"))],
                    required_anchor_tokens=anchors, assertion_complete=assertion_complete,
                )
                snapshot = _snapshot(result)
                self.assertEqual(snapshot["steps"][0]["code"], expected_code)
                if expected_code != "NONEDITABLE_FALLBACK_SUPPORT":
                    self.assertEqual(snapshot["final_score"], 0)

    def test_prepolicy_renormalization_records_actual_existing_behavior(self):
        with confidence_capture_scope():
            original = _start(_result("MISLEADING", 0.75))
            capped = dict(original, confidence_score=75)
            capture_prepolicy_cap(original, capped, normalized=75,
                                  code="STRUCTURED_MISLEADING_LIMIT", limit=85)
            snapshot = _snapshot(capped)
            self.assertEqual(snapshot["base_score"], 0.75)
            self.assertEqual(snapshot["steps"][0]["code"], "NORMALIZE_FRACTIONAL_SCORE")
            self.assertEqual(snapshot["final_score"], 75)

    def test_final_persistence_limits_and_mismatch(self):
        with confidence_capture_scope():
            result = _start(_result("FACT", 100))
            snapshot = _snapshot(result, 99)
            self.assertEqual(snapshot["steps"][-1]["code"], "PERSISTENCE_AI_LIMIT")
            self.assertIsNone(_snapshot(result, 98))
            unverified = _start(_result("UNVERIFIED", 80))
            self.assertEqual(_snapshot(unverified, 49)["final_score"], 49)

    def test_metadata_failure_preserves_existing_result(self):
        groups = [_group(_item("SUPPORTS"))]
        expected = calibrate_verdict_confidence(_result(), groups)
        with confidence_capture_scope():
            original = _start(_result())
            with patch("api.verification.confidence_capture._cap", side_effect=ValueError("synthetic")):
                result = calibrate_verdict_confidence(original, groups)
            self.assertEqual(result, expected)
            self.assertIsNone(_snapshot(result))


class ConfidenceEvaluatorCaptureTests(SimpleTestCase):
    def _evaluate(self, responses, **kwargs):
        with patch("api.services.call_llm_with_fallback", side_effect=responses) as call, \
                patch("api.services.groq_bounded_fallback_enabled", return_value=False):
            result = services.evaluate_claim_with_persisted_evidence(
                "Example factual claim.", "Persisted evidence.", **kwargs,
            )
            return result, call.call_count

    def test_primary_evaluator_score_and_contract_parity(self):
        output = json.dumps(_result("FACT", 96))
        expected, expected_calls = self._evaluate([output])
        with confidence_capture_scope():
            result, calls = self._evaluate([output])
            self.assertEqual(result, expected)
            self.assertEqual(calls, expected_calls)
            self.assertEqual(_snapshot(result)["origin"], "PRIMARY_EVALUATOR")
            self.assertEqual(_snapshot(result)["base_score"], 96)

    def test_secondary_audit_replaces_origin_not_arithmetic_deduction(self):
        initial = _result("MISLEADING", 96, contextual_basis_kind="MISSING_CONTEXT",
                          contextual_basis_evidence_ids=["basis"])
        audited = _result("FACT", 88)
        with confidence_capture_scope():
            result, calls = self._evaluate([json.dumps(initial), json.dumps(audited)])
            self.assertEqual(calls, 2)
            snapshot = _snapshot(result)
            self.assertEqual(snapshot["origin"], "SECONDARY_EVALUATOR")
            self.assertEqual(snapshot["origin_reason"], "MISLEADING_MATERIALITY_AUDIT")
            self.assertEqual(snapshot["base_score"], 88)

    def test_structured_misleading_shortcut_records_actual_85_ceiling(self):
        initial = _result("MISLEADING", 96, contextual_basis_kind="FALSE_CONTEXT",
                          contextual_basis_evidence_ids=["basis"])
        groups = [_group(_item("REFUTES", evidence_id="basis"),
                         _item("SUPPORTS", evidence_id="support"))]
        with confidence_capture_scope():
            result, calls = self._evaluate([json.dumps(initial)],
                                           official_misleading_evidence_ids=["basis"],
                                           evidence_groups=groups)
            self.assertEqual(calls, 1)
            self.assertEqual(result["confidence_score"], 85)
            calibrated = calibrate_verdict_confidence(result, groups)
            snapshot = _snapshot(calibrated)
            self.assertEqual(snapshot["base_score"], 96)
            self.assertEqual(snapshot["steps"][0]["code"], "STRUCTURED_MISLEADING_LIMIT")
            self.assertEqual(snapshot["final_score"], 85)

    def test_fixed_satire_audit_score_has_rule_origin(self):
        groups = [_group(_item("CONTEXT", evidence_id="basis",
                              content="The same viral list was explicitly labeled satire by the parody page."))]
        initial = _result("FAKE", 92)
        audited = {"provenance": "DIRECT_SATIRE_PROVENANCE", "evidence_aliases": ["S1"]}
        with confidence_capture_scope():
            result, calls = self._evaluate([json.dumps(initial), json.dumps(audited)],
                                           evidence_groups=groups)
            self.assertEqual(calls, 2)
            self.assertEqual(result["verdict"], "SATIRE")
            calibrated = calibrate_verdict_confidence(result, groups)
            snapshot = _snapshot(calibrated)
            self.assertEqual(snapshot["origin"], "RULE_ASSIGNED")
            self.assertEqual(snapshot["origin_reason"], "SATIRE_PROVENANCE_AUDIT")
            self.assertEqual(snapshot["base_score"], 95)

    def test_blank_and_error_fallbacks_are_not_model_estimates(self):
        with confidence_capture_scope(), patch("api.services.call_llm_with_fallback") as call:
            result = services.evaluate_claim_with_persisted_evidence("Claim", "")
            call.assert_not_called()
            self.assertEqual(_snapshot(result)["origin_reason"], "NO_PERSISTED_EVIDENCE")
        with confidence_capture_scope():
            result, calls = self._evaluate([ValueError("synthetic error")])
            self.assertEqual(calls, 1)
            self.assertEqual(_snapshot(result)["origin_reason"], "PERSISTED_EVALUATOR_ERROR")
