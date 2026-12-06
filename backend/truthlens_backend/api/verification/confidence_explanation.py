"""Plain-language public projection of a private, validated confidence trace.

No provider metadata, raw scores, step history or arbitrary strings are
returned. This module does not infer evidence measurements or call a model.
"""
import logging

from .confidence_trace import validate_snapshot

logger = logging.getLogger(__name__)

_CAVEAT = (
    "Confidence reflects the automated assessment of available evidence. "
    "It does not guarantee that the conclusion is correct."
)
_FORENSIC_CAVEAT = (
    "This score concerns signs of AI-generated imagery, not the truth of a claim. "
    "Image analysis is not definitive proof."
)
_SATIRE_SHORTCUTS = {"SATIRE_TEXT_IMAGE_SHORTCUT", "SATIRE_URL_SHORTCUT"}
_FALLBACK_EXPLANATIONS = {
    "CONTEXT_LIMITED": "The submitted information does not identify the claim clearly enough to search for reliable evidence.",
    "MEDIA_RETRIEVAL_FAILED": "The submitted image could not be retrieved for analysis.",
    "NO_PERSISTED_EVIDENCE": "There was not enough usable evidence to evaluate the claim.",
    "LEGACY_EVALUATOR_ERROR": "The available evidence could not be fully evaluated.",
    "PERSISTED_EVALUATOR_ERROR": "The available evidence could not be fully evaluated.",
    "WEB_RETRIEVAL_FAILED": "Relevant information could not be retrieved for analysis.",
    "SATIRE_PROVENANCE_UNRESOLVED": "The origin of the content as satire or parody could not be established.",
    "MISLEADING_MATERIALITY_UNRESOLVED": "The evidence could not establish whether missing context materially changes the claim.",
    "FAKE_NONCONFIRMATION_UNRESOLVED": "The evidence does not confirm the claim, but that alone does not establish that it is false.",
    "FALSE_CONTEXT_UNRESOLVED": "The evidence could not distinguish a false claim from genuine material presented out of context.",
    "NONMEDIA_RELATIONSHIP_UNRESOLVED": "The evidence could not establish whether the factual relationship described in the claim is correct.",
    "STRUCTURED_MISLEADING_UNRESOLVED": "The available evidence could not establish a sufficiently reliable conclusion.",
}
_BASIS_EXPLANATIONS = {
    "MISSING_CONTEXT": "Relevant evidence identifies missing information that changes the meaning of the claim.",
    "PARTIAL_TRUTH": "Relevant evidence identifies a genuine element alongside a material inaccuracy.",
    "FALSE_CONTEXT": "Relevant evidence establishes that genuine material is presented in a materially different context.",
    "SATIRE_ORIGIN_OF_MISINFORMATION": "Relevant evidence connects the misleading claim to material that originated as satire.",
    "SATIRE_PROVENANCE": "Relevant evidence establishes that the submitted content originated as satire or parody.",
}
_LIMIT_REASONS = {
    "SOURCE_IDENTITY_LIMIT": "The conclusion has limited corroboration across distinct sources.",
    "EVIDENCE_QUALITY_LIMIT": "The relevance and directness of the available evidence limit confidence.",
    "CONFLICT_LIMIT": "Conflicting evidence limits confidence in the conclusion.",
    "CONTEXTUAL_BASIS_LIMIT": "The evidence does not fully establish the context needed for this conclusion.",
    "MISLEADING_MATERIALITY_FALLBACK_LIMIT": "Some uncertainty remains about how the missing or incorrect context changes the claim.",
    "STRUCTURED_MISLEADING_LIMIT": "Some uncertainty remains about the contextual conclusion.",
    "ABSOLUTE_AI_LIMIT": "Automated analysis cannot establish complete certainty.",
    "PERSISTENCE_AI_LIMIT": "Automated analysis cannot establish complete certainty.",
}


def _criterion(key, title, status, description):
    return {"key": key, "title": title, "status": status, "description": description}


def _evidence_criteria(factors, verdict):
    count = factors["contributing_source_count"]
    contextual = factors["evidence_basis"] == "CONTEXTUAL"
    relationship = (
        "provide evidence relevant to the context behind the conclusion"
        if contextual else
        "provide evidence contradicting the claim" if verdict == "FAKE" else
        "provide evidence supporting the claim"
    )
    if count == 0:
        source_text = "No distinct source supplied usable evidence for the conclusion."
        source_status = "Insufficient"
    elif count == 1:
        source_text = (
            "One distinct source contributes usable evidence for the conclusion. "
            "Further corroboration would strengthen confidence."
        )
        source_status = "Limited"
    else:
        source_text = (
            f"{count} distinct sources {relationship}. "
            "Distinct sources are not necessarily independent of one another."
        )
        source_status = "Corroborated"
    criteria = [_criterion("sources", "Source corroboration", source_status, source_text)]

    quality = factors["average_quality"]
    if quality is None:
        quality_status = "Insufficient"
        quality_text = "There was not enough qualifying evidence to assess its combined relevance and directness."
    elif quality < 0.60:
        quality_status = "Limited"
        quality_text = "The evidence has limited combined relevance and directness to the claim."
    elif quality < 0.75:
        quality_status = "Moderate"
        quality_text = "The evidence relates to the claim, but its relevance or directness has meaningful limitations."
    elif quality < 0.90:
        quality_status = "Strong"
        quality_text = "The evidence has strong combined relevance and directness, though limitations remain."
    else:
        quality_status = "Very strong"
        quality_text = "The contributing evidence is highly relevant and direct on average."
    criteria.append(_criterion("quality", "Evidence quality", quality_status, quality_text))

    if contextual:
        valid = factors["contextual_basis_status"] == "VALID"
        criteria.append(_criterion(
            "context", "Satire origin" if verdict == "SATIRE" else "Claim context",
            "Established" if valid else "Not established",
            _BASIS_EXPLANATIONS[factors["contextual_basis_kind"]] if valid else
            "The evidence does not fully establish the context or origin required for this conclusion.",
        ))
    elif factors["conflict_level"] is not None:
        level = factors["conflict_level"]
        if level == "STRONG":
            status = "Strong conflict"
            text = "Strong assessed evidence conflicts with the proposed conclusion."
        elif level == "MODERATE":
            status = "Some conflict"
            text = "Meaningful conflicting evidence was identified among the assessed sources."
        else:
            status = "No major conflict found"
            text = "No moderate or strong conflicting evidence was identified in the assessed sources. This does not rule out other contradictory information."
        if count == 0 and level == "NONE":
            status = "Not established"
            text = "No usable evidence supports the conclusion, so agreement cannot be established."
        criteria.append(_criterion("consistency", "Evidence consistency", status, text))
    return criteria


def _limitations(snapshot):
    # Only identify a ceiling as binding when the actual score reached it.
    # A lower evaluator estimate must not be attributed to a higher ceiling.
    final = snapshot["final_score"]
    reasons = []
    for step in snapshot["steps"]:
        if (step["kind"] == "CAP" and step["limit"] == final
                and step["code"] in _LIMIT_REASONS):
            reason = _LIMIT_REASONS[step["code"]]
            if reason not in reasons:
                reasons.append(reason)
    if reasons:
        return " ".join(reasons)
    return (
        "The automated assessment was less certain than the available evidence would permit. "
        "The score reflects that remaining uncertainty rather than assuming complete certainty."
        if snapshot["factors"]["evidence_basis"] != "NOT_ASSESSED" else
        "The available analysis does not establish complete certainty."
    )


def build_confidence_explanation(raw, *, expected_score, expected_verdict):
    """Return only user-facing criteria and explanations, or None.

    API eligibility (institutional authority, effective verdict, lifecycle) is
    checked by the result assembler. The raw stored JSON is never forwarded.
    """
    try:
        snapshot = validate_snapshot(raw, expected_score=expected_score,
                                     expected_verdict=expected_verdict)
        if snapshot is None:
            return None

        verdict = snapshot["final_verdict"]
        factors = snapshot["factors"]
        reason = snapshot["origin_reason"]
        criteria = []
        caveat = _CAVEAT
        scope = "claim"
        if snapshot["scope"] == "IMAGE_FORENSIC":
            scope = "image"
            criteria.append(_criterion(
                "image", "Image analysis", "AI-generation indicators",
                "The image analysis detected signs consistent with AI-generated imagery.",
            ))
            limitation = "Image detection cannot establish certainty about an image's origin."
            caveat = _FORENSIC_CAVEAT
        elif verdict == "UNVERIFIED":
            codes = {step["code"] for step in snapshot["steps"]
                     if step["status"] == "DOWNGRADED"}
            if "FALLBACK_ASSERTION_INCOMPLETE" in codes:
                detail = "The submitted information does not state a complete factual claim."
            elif "FALLBACK_IDENTITY_UNSUPPORTED" in codes:
                detail = "The evidence could not establish a conclusion about the specific person, entity or claim submitted."
            elif "DECISIVE_SUPPORT" in codes:
                detail = "The available evidence does not directly support a definitive conclusion."
            else:
                detail = _FALLBACK_EXPLANATIONS.get(
                    reason, "The available evidence does not establish a sufficiently reliable conclusion."
                )
            criteria.append(_criterion("sufficiency", "Evidence sufficiency", "Inconclusive", detail))
            # Metrics for an abandoned verdict must not be presented as
            # measurements supporting the final UNVERIFIED result.
            limitation = "A definitive conclusion requires enough relevant, direct evidence. Lack of confirmation does not mean a claim is false."
        elif reason in _SATIRE_SHORTCUTS:
            criteria.append(_criterion(
                "context", "Satire origin", "Identified",
                "The submitted content matches a known satire or parody source. "
                "This classification concerns its origin, not the truth of every detail.",
            ))
            limitation = "Identifying the source as satire does not independently verify every factual detail."
        elif (factors["evidence_basis"] != "NOT_ASSESSED"
              and factors["evaluated_verdict"] == verdict):
            criteria = _evidence_criteria(factors, verdict)
            limitation = _limitations(snapshot)
        else:
            # Legacy/no-assessment paths have no measured criteria. Do not
            # imply that relevance, corroboration or conflict were assessed.
            criteria.append(_criterion(
                "assessment", "Available evidence", "Limited breakdown",
                "A detailed assessment of the contributing sources is not available for this result.",
            ))
            limitation = "The available analysis does not establish complete certainty."

        return {"scope": scope, "criteria": criteria,
                "limitation": limitation, "caveat": caveat}
    except Exception:
        logger.debug("Public confidence explanation unavailable", exc_info=True)
        return None
