import math
import re
from collections.abc import Iterable
from numbers import Real

from ..models import VerificationEvidence
from .evidence_dossier import ReasoningEvidenceGroup
from .confidence_capture import capture_calibration, capture_guard, carry_trace


_UNVERIFIED_MAX = 49.0
_ABSOLUTE_AI_MAX = 99.0

_TOPOLOGY_CAPS = {
    0: 60.0,
    1: 90.0,
    2: 95.0,
}
_THREE_PLUS_CAP = 97.0

_USABLE_SCORE_FLOOR = 0.50
_MODERATE_CONFLICT_FLOOR = 0.60
_STRONG_CONFLICT_FLOOR = 0.80

_CONSISTENT_STANCES = {
    "FACT": frozenset({VerificationEvidence.Stance.SUPPORTS}),
    "FAKE": frozenset({VerificationEvidence.Stance.REFUTES}),
}
_CONTEXTUAL_VERDICTS = frozenset({"MISLEADING", "SATIRE"})
_MISLEADING_BASIS_KINDS = frozenset({
    "MISSING_CONTEXT",
    "PARTIAL_TRUTH",
    "FALSE_CONTEXT",
    "SATIRE_ORIGIN_OF_MISINFORMATION",
})
_SATIRE_BASIS_KINDS = frozenset({"SATIRE_PROVENANCE"})
_CONTEXTUAL_BASIS_STANCES = frozenset({
    VerificationEvidence.Stance.SUPPORTS,
    VerificationEvidence.Stance.REFUTES,
    VerificationEvidence.Stance.CONTEXT,
})
_CONTEXTUAL_INCOMPLETE_MAX = 60.0
_OPPOSING_STANCES = {
    "FACT": frozenset({VerificationEvidence.Stance.REFUTES}),
    "FAKE": frozenset({VerificationEvidence.Stance.SUPPORTS}),
}


def _valid_unit_score(value):
    return (
        isinstance(value, Real)
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and 0.0 <= float(value) <= 1.0
    )


def _item_quality(item):
    if not (
        _valid_unit_score(item.relevance_score)
        and _valid_unit_score(item.directness_score)
    ):
        return None
    return min(float(item.relevance_score), float(item.directness_score))


def _normalized_confidence(value):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError("confidence_score must be numeric")
    value = float(value)
    if not math.isfinite(value) or not 0.0 <= value <= 100.0:
        raise ValueError("confidence_score must be between 0 and 100")
    return value


def _quality_cap(qualities):
    if not qualities:
        return 60.0
    average_quality = sum(qualities) / len(qualities)
    if average_quality < 0.60:
        return 70.0
    if average_quality < 0.75:
        return 85.0
    if average_quality < 0.90:
        return 93.0
    return 97.0


def _topology_cap(group_count):
    if group_count >= 3:
        return _THREE_PLUS_CAP
    return _TOPOLOGY_CAPS[group_count]


def _score_text(value):
    return f"{value:g}"


def _score_context(verdict, final_score, supporting_group_count, conflict_level):
    score = _score_text(final_score)
    if verdict == "UNVERIFIED":
        return (
            "Evidence remains insufficient for a decisive verdict; "
            f"final confidence is {score}%."
        )
    if conflict_level == "strong":
        return (
            "Strong conflicting assessed source identities limit automated "
            f"evidence confidence to {score}%."
        )
    if conflict_level == "moderate":
        return (
            "Conflicting assessed source identities limit automated evidence "
            f"confidence to {score}%."
        )

    contextual_verdict = verdict in {"MISLEADING", "SATIRE"}
    if supporting_group_count == 0:
        if contextual_verdict:
            return (
                "No usable assessed evidence contributes to this verdict; "
                f"final confidence is {score}%."
            )
        return (
            "No usable assessed evidence supports this verdict; "
            f"final confidence is {score}%."
        )
    if supporting_group_count == 1:
        if contextual_verdict:
            return (
                "One distinct source identity contributes assessed evidence "
                f"to this verdict; final confidence is {score}%."
            )
        return (
            "One distinct source identity supports this verdict; "
            f"final confidence is {score}%."
        )
    if supporting_group_count == 2:
        if contextual_verdict:
            return (
                "Two distinct source identities contribute assessed evidence "
                f"to this verdict; final confidence is {score}%."
            )
        return (
            "Two distinct source identities support this verdict; "
            f"final confidence is {score}%."
        )
    if contextual_verdict:
        return (
            f"{supporting_group_count} distinct source identities contribute "
            f"assessed evidence to this verdict; final confidence is {score}%."
        )
    return (
        f"{supporting_group_count} distinct source identities support this verdict; "
        f"final confidence is {score}%."
    )


def _contextual_basis_score_context(
    verdict,
    final_score,
    source_identity_count,
    *,
    complete,
):
    score = _score_text(final_score)
    if not complete:
        if verdict == "MISLEADING":
            return (
                "Required misleading-context basis is not tied to usable persisted "
                f"evidence; final confidence is {score}%."
            )
        return (
            "Satirical provenance is not tied to usable persisted evidence; "
            f"final confidence is {score}%."
        )

    if verdict == "MISLEADING":
        label = "Validated misleading-context basis"
    else:
        label = "Validated satire provenance"

    if source_identity_count == 1:
        identities = "one distinct source identity"
    elif source_identity_count == 2:
        identities = "two distinct source identities"
    else:
        identities = f"{source_identity_count} distinct source identities"
    return (
        f"{label} spans {identities}; final confidence is {score}%."
    )


def _contextual_basis_qualities(verdict_result, verdict, evidence_groups, *, selections=None):
    basis_kind = verdict_result.get("contextual_basis_kind")
    basis_ids = verdict_result.get("contextual_basis_evidence_ids")

    if (
        not isinstance(basis_ids, list)
        or not basis_ids
        or len(basis_ids) > 128
        or any(type(value) is not str or not value for value in basis_ids)
        or len(set(basis_ids)) != len(basis_ids)
    ):
        return None

    allowed_kinds = (
        _MISLEADING_BASIS_KINDS
        if verdict == "MISLEADING"
        else _SATIRE_BASIS_KINDS
    )
    if type(basis_kind) is not str or basis_kind not in allowed_kinds:
        return None

    requested_ids = set(basis_ids)
    matched_ids = set()
    basis_qualities = []

    for group in evidence_groups:
        best_quality = None
        best_item = None
        for item in group.evidence:
            evidence_link_id = str(item.evidence_link_id)
            if evidence_link_id not in requested_ids:
                continue

            matched_ids.add(evidence_link_id)
            quality = _item_quality(item)
            if (
                quality is None
                or quality < _USABLE_SCORE_FLOOR
                or item.stance not in _CONTEXTUAL_BASIS_STANCES
            ):
                return None
            if best_quality is None or quality > best_quality:
                best_item = item
            best_quality = (
                quality if best_quality is None else max(best_quality, quality)
            )

        if best_quality is not None:
            basis_qualities.append(best_quality)
            if selections is not None:
                selections.append((group, best_item, best_quality))

    if matched_ids != requested_ids or not basis_qualities:
        return None
    return basis_qualities


def has_usable_contextual_basis(
    verdict_result: dict,
    evidence_groups: Iterable[ReasoningEvidenceGroup],
    verdict: str,
) -> bool:
    """Return whether contextual basis IDs resolve to usable assessed evidence."""
    if (
        not isinstance(verdict_result, dict)
        or verdict_result.get("verdict") != verdict
    ):
        return False
    return _contextual_basis_qualities(
        verdict_result,
        verdict,
        tuple(evidence_groups),
    ) is not None


def has_claim_scoped_satire_support(
    verdict_result: dict,
    evidence_groups: Iterable[ReasoningEvidenceGroup],
) -> bool:
    """Require SATIRE provenance IDs to resolve to usable assessed evidence."""
    if (
        not isinstance(verdict_result, dict)
        or verdict_result.get("verdict") != "SATIRE"
    ):
        return False
    return has_usable_contextual_basis(
        verdict_result,
        evidence_groups,
        "SATIRE",
    )


def has_claim_scoped_misleading_support(
    verdict_result: dict,
    evidence_groups: Iterable[ReasoningEvidenceGroup],
) -> bool:
    """Return whether assessed evidence can safely backstop MISLEADING.

    This is intentionally stricter than ordinary contextual confidence
    calibration. It is used only when the separate materiality audit cannot
    complete. Preserving MISLEADING requires:
    - a valid persisted contextual basis tied to actual assessed evidence; and
    - at least one usable SUPPORTS item and one usable REFUTES item for the
      exact submitted claim.

    Broader CONTEXT-only nuance therefore cannot keep a misleading verdict alive
    after an audit outage.
    """
    if (
        not isinstance(verdict_result, dict)
        or verdict_result.get("verdict") != "MISLEADING"
    ):
        return False

    evidence_groups = tuple(evidence_groups)
    if _contextual_basis_qualities(
        verdict_result,
        "MISLEADING",
        evidence_groups,
    ) is None:
        return False

    has_support = False
    has_refute = False
    for group in evidence_groups:
        for item in group.evidence:
            quality = _item_quality(item)
            if quality is None or quality < _USABLE_SCORE_FLOOR:
                continue
            if item.stance == VerificationEvidence.Stance.SUPPORTS:
                has_support = True
            elif item.stance == VerificationEvidence.Stance.REFUTES:
                has_refute = True
            if has_support and has_refute:
                return True

    return False


def _calibrate_contextual_verdict(verdict_result, verdict, confidence, evidence_groups):
    selections = []
    basis_qualities = _contextual_basis_qualities(
        verdict_result,
        verdict,
        evidence_groups,
        selections=selections,
    )
    if basis_qualities is None:
        final_score = min(
            confidence,
            _ABSOLUTE_AI_MAX,
            _CONTEXTUAL_INCOMPLETE_MAX,
        )
        result = dict(verdict_result)
        result["confidence_score"] = final_score
        result["score_context"] = _contextual_basis_score_context(
            verdict,
            final_score,
            0,
            complete=False,
        )
        return capture_calibration(
            verdict_result, result,
            caps=(("ABSOLUTE_AI_LIMIT", _ABSOLUTE_AI_MAX),
                  ("CONTEXTUAL_BASIS_LIMIT", _CONTEXTUAL_INCOMPLETE_MAX)),
            qualities=(), contextual=True, basis_complete=False,
            contributors=(), conflicts=(),
        )

    source_identity_count = len(basis_qualities)
    topology_limit = _topology_cap(source_identity_count)
    quality_limit = _quality_cap(basis_qualities)
    ceiling = min(_ABSOLUTE_AI_MAX, topology_limit, quality_limit)
    final_score = min(confidence, ceiling)
    result = dict(verdict_result)
    result["confidence_score"] = final_score
    result["score_context"] = _contextual_basis_score_context(
        verdict,
        final_score,
        source_identity_count,
        complete=True,
    )
    return capture_calibration(
        verdict_result, result,
        caps=(("ABSOLUTE_AI_LIMIT", _ABSOLUTE_AI_MAX),
              ("SOURCE_IDENTITY_LIMIT", topology_limit),
              ("EVIDENCE_QUALITY_LIMIT", quality_limit)),
        qualities=basis_qualities, contextual=True, basis_complete=True,
        contributors=selections, conflicts=(),
    )


def enforce_noneditable_fallback_evidence_support(
    verdict_result: dict,
    evidence_groups: Iterable[ReasoningEvidenceGroup],
    *,
    required_anchor_tokens=(),
    assertion_complete=True,
) -> dict:
    """Fail closed when an ambiguity fallback lacks assessed verdict evidence.

    IMAGE/URL submissions that only proceed after a strict insufficient-context
    gate are allowed broader recall, but not weaker conclusion standards. A
    decisive verdict must be tied to usable current-run assessed evidence.
    """
    if not isinstance(verdict_result, dict):
        raise TypeError("verdict_result must be a dictionary")

    result = dict(verdict_result)
    verdict = result.get("verdict")
    evidence_groups = tuple(evidence_groups)

    if not assertion_complete:
        result.update({
            "verdict": "UNVERIFIED",
            "reasoning": (
                "The submitted content identifies a topic, but it does not state "
                "the specific factual action, state, or relation to verify. The "
                "retrieved evidence may provide related background, but TruthLens "
                "will not use that evidence to invent the missing proposition."
            ),
            "summary": (
                "The submitted content identifies a topic, but does not state a "
                "complete factual proposition that can be verified without adding "
                "meaning not present in the submission."
            ),
            "confidence_score": 0,
            "score_context": (
                "The submitted fallback text lacks an explicit factual action, state, "
                "or relation required for a decisive verdict."
            ),
            "contextual_basis_kind": "NONE",
            "contextual_basis_evidence_ids": [],
        })
        return capture_guard(
            verdict_result, result, code="FALLBACK_ASSERTION_INCOMPLETE",
            kind="SET", status="DOWNGRADED",
        )

    if verdict == "UNVERIFIED":
        return capture_guard(
            verdict_result, result, code="NONEDITABLE_FALLBACK_SUPPORT",
            status="NOT_APPLICABLE",
        )

    anchors = {
        str(token).strip().casefold()
        for token in required_anchor_tokens
        if str(token).strip()
    }

    def evidence_has_anchor(item):
        content = getattr(item, "content", None)
        if not isinstance(content, str):
            return False
        evidence_tokens = {
            token.casefold()
            for token in re.findall(r"\b[\w'’.-]+\b", content, flags=re.UNICODE)
        }
        return bool(anchors & evidence_tokens)

    # A fallback that still has no explicit actor/entity anchor may retrieve
    # potentially useful context, but must never turn an amount/action match
    # into a factual attribution.
    supported = False
    if anchors:
        consistent_stances = _CONSISTENT_STANCES.get(verdict)
        if consistent_stances is not None:
            for group in evidence_groups:
                for item in group.evidence:
                    quality = _item_quality(item)
                    if (
                        quality is not None
                        and quality >= _USABLE_SCORE_FLOOR
                        and item.stance in consistent_stances
                        and evidence_has_anchor(item)
                    ):
                        supported = True
                        break
                if supported:
                    break
        elif verdict in _CONTEXTUAL_VERDICTS:
            basis_qualities = _contextual_basis_qualities(
                result,
                verdict,
                evidence_groups,
            )
            basis_ids = {
                str(value)
                for value in result.get("contextual_basis_evidence_ids", [])
                if value
            }
            supported = basis_qualities is not None and any(
                str(item.evidence_link_id) in basis_ids and evidence_has_anchor(item)
                for group in evidence_groups
                for item in group.evidence
            )

    if supported:
        return capture_guard(
            verdict_result, result, code="NONEDITABLE_FALLBACK_SUPPORT", status="PASSED",
        )

    result.update({
        "verdict": "UNVERIFIED",
        "reasoning": (
            "The retrieved evidence did not provide a usable, source-aligned basis "
            "for a decisive conclusion while preserving the identity information "
            "explicitly present in the submitted content. TruthLens therefore "
            "abstains rather than attaching unrelated evidence to the claim."
        ),
        "summary": (
            "The available evidence did not directly support a decisive conclusion "
            "for the context-limited submitted claim."
        ),
        "confidence_score": 0,
        "score_context": (
            "No usable assessed evidence both supports the verdict and preserves an explicit submitted identity anchor."
        ),
        "contextual_basis_kind": "NONE",
        "contextual_basis_evidence_ids": [],
    })
    return capture_guard(
        verdict_result, result, code="FALLBACK_IDENTITY_UNSUPPORTED",
        kind="SET", status="DOWNGRADED",
    )



def enforce_decisive_evidence_support(
    verdict_result: dict,
    evidence_groups: Iterable[ReasoningEvidenceGroup],
    *,
    fail_on_completed_low_quality: bool = False,
) -> dict:
    """Fail closed when an automated FACT/FAKE has no usable aligned evidence.

    This is intentionally narrower than conflict handling. A decisive verdict
    survives when at least one assessed evidence item meets the existing usable
    quality floor and has the stance aligned with that verdict. MISLEADING and
    SATIRE retain their dedicated contextual-basis policies.
    """
    if not isinstance(verdict_result, dict):
        raise TypeError("verdict_result must be a dictionary")

    result = dict(verdict_result)
    verdict = result.get("verdict")
    consistent_stances = _CONSISTENT_STANCES.get(verdict)
    if consistent_stances is None:
        return capture_guard(
            verdict_result, result, code="DECISIVE_SUPPORT", status="NOT_APPLICABLE",
        )

    assessment_completed = False
    has_usable_assessed_evidence = False
    for group in tuple(evidence_groups):
        for item in group.evidence:
            quality = _item_quality(item)
            if quality is None:
                continue
            assessment_completed = True
            if quality < _USABLE_SCORE_FLOOR:
                continue
            has_usable_assessed_evidence = True
            if item.stance in consistent_stances:
                return capture_guard(
                    verdict_result, result, code="DECISIVE_SUPPORT", status="PASSED",
                )

    # Preserve the original best-effort behavior when assessment is genuinely
    # unavailable. Callers may opt into stricter live-web handling so a completed
    # but uniformly low-quality assessment cannot backstop a decisive FACT/FAKE.
    if not has_usable_assessed_evidence and not (
        fail_on_completed_low_quality and assessment_completed
    ):
        return capture_guard(
            verdict_result, result, code="DECISIVE_SUPPORT",
            status="LOW_QUALITY_PRESERVED" if assessment_completed else "ASSESSMENT_UNAVAILABLE",
        )

    final_score = min(
        _normalized_confidence(result.get("confidence_score", 0)),
        _UNVERIFIED_MAX,
    )
    result.update({
        "verdict": "UNVERIFIED",
        "reasoning": (
            "The current-run assessed evidence does not provide a usable "
            "source-aligned basis for the proposed decisive factual conclusion. "
            "TruthLens therefore abstains rather than presenting an unsupported "
            "FACT or FAKE verdict."
        ),
        "summary": (
            "The available assessed evidence was not strong enough to support "
            "a decisive automated factual verdict, so this claim remains unverified."
        ),
        "confidence_score": final_score,
        "score_context": (
            "No usable assessed evidence supports a decisive automated verdict; "
            f"final confidence is {_score_text(final_score)}%."
        ),
        "contextual_basis_kind": "NONE",
        "contextual_basis_evidence_ids": [],
    })
    return capture_guard(
        verdict_result, result, code="DECISIVE_SUPPORT",
        status="DOWNGRADED", limit=_UNVERIFIED_MAX,
    )


def calibrate_verdict_confidence(
    verdict_result: dict,
    evidence_groups: Iterable[ReasoningEvidenceGroup],
) -> dict:
    """Apply deterministic evidence-topology ceilings to an AI verdict score.

    Source identity is deliberately weaker than editorial independence. The
    function never infers ownership, syndication, authority, or credibility.
    Multiple records inside one source identity contribute at most once.
    """
    if not isinstance(verdict_result, dict):
        raise TypeError("verdict_result must be a dictionary")

    verdict = verdict_result.get("verdict")
    confidence = _normalized_confidence(
        verdict_result.get("confidence_score", 0)
    )
    result = dict(verdict_result)
    evidence_groups = tuple(evidence_groups)

    if verdict == "UNVERIFIED":
        final_score = min(confidence, _UNVERIFIED_MAX)
        result["confidence_score"] = final_score
        result["score_context"] = _score_context(
            verdict, final_score, 0, None,
        )
        return capture_calibration(
            verdict_result, result, caps=(("UNVERIFIED_LIMIT", _UNVERIFIED_MAX),),
        )

    if verdict in _CONTEXTUAL_VERDICTS:
        return _calibrate_contextual_verdict(
            verdict_result,
            verdict,
            confidence,
            evidence_groups,
        )

    consistent_stances = _CONSISTENT_STANCES.get(verdict)
    if consistent_stances is None:
        # Unknown/non-user-facing verdicts are validated elsewhere. Do not
        # silently invent confidence semantics for them.
        return carry_trace(verdict_result, result)

    opposing_stances = _OPPOSING_STANCES.get(verdict, frozenset())
    supporting_qualities = []
    conflict_qualities = []
    contributors = []
    conflicts = []

    for group in evidence_groups:
        best_support = None
        best_conflict = None
        support_item = None
        conflict_item = None
        for item in group.evidence:
            quality = _item_quality(item)
            if quality is None or quality < _USABLE_SCORE_FLOOR:
                continue
            if item.stance in consistent_stances:
                if best_support is None or quality > best_support:
                    support_item = item
                best_support = (
                    quality if best_support is None else max(best_support, quality)
                )
            if item.stance in opposing_stances:
                if best_conflict is None or quality > best_conflict:
                    conflict_item = item
                best_conflict = (
                    quality if best_conflict is None else max(best_conflict, quality)
                )
        if best_support is not None:
            supporting_qualities.append(best_support)
            contributors.append((group, support_item, best_support))
        if best_conflict is not None:
            conflict_qualities.append(best_conflict)
            if best_conflict >= _MODERATE_CONFLICT_FLOOR:
                conflicts.append((group, conflict_item, best_conflict))

    supporting_group_count = len(supporting_qualities)
    topology_limit = _topology_cap(supporting_group_count)
    quality_limit = _quality_cap(supporting_qualities)
    ceiling = min(_ABSOLUTE_AI_MAX, topology_limit, quality_limit)
    caps = [("ABSOLUTE_AI_LIMIT", _ABSOLUTE_AI_MAX),
            ("SOURCE_IDENTITY_LIMIT", topology_limit),
            ("EVIDENCE_QUALITY_LIMIT", quality_limit)]

    conflict_level = None
    if any(q >= _STRONG_CONFLICT_FLOOR for q in conflict_qualities):
        ceiling = min(ceiling, 75.0)
        conflict_level = "strong"
        caps.append(("CONFLICT_LIMIT", 75.0))
    elif any(q >= _MODERATE_CONFLICT_FLOOR for q in conflict_qualities):
        ceiling = min(ceiling, 85.0)
        conflict_level = "moderate"
        caps.append(("CONFLICT_LIMIT", 85.0))

    final_score = min(confidence, ceiling)
    result["confidence_score"] = final_score
    result["score_context"] = _score_context(
        verdict,
        final_score,
        supporting_group_count,
        conflict_level,
    )
    return capture_calibration(
        verdict_result, result, caps=caps, qualities=supporting_qualities,
        conflict_level=conflict_level, contributors=contributors, conflicts=conflicts,
    )
