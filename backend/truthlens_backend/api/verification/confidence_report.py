"""Report-only projection of automated confidence and source attribution.

The existing compact API is unchanged. Source indexes point only to an exact
URL in the claim's already-public source cards; the private trace's IDs and
URLs are never returned directly. A card is a source link, not a guarantee
that the card excerpt is the exact passage selected by calibration.
"""
import logging

from .confidence_attribution import safe_source_url
from .confidence_explanation import build_confidence_explanation
from .confidence_trace import validate_snapshot

logger = logging.getLogger(__name__)


def _public_source_indexes(sources):
    indexes = {}
    if not isinstance(sources, list):
        return indexes
    for index, source in enumerate(sources):
        if not isinstance(source, dict) or source.get("provenance") != "PERSISTED_EVIDENCE":
            continue
        url = safe_source_url(source.get("url"))
        if url is not None:
            indexes.setdefault(url, index)
    return indexes


def build_confidence_report(raw, *, expected_score, expected_verdict, sources):
    """Describe the saved automated assessment, not a human decision."""
    try:
        snapshot = validate_snapshot(raw, expected_score=expected_score,
                                     expected_verdict=expected_verdict)
        if snapshot is None:
            return None
        explanation = build_confidence_explanation(
            snapshot, expected_score=expected_score, expected_verdict=expected_verdict,
        )
        if explanation is None:
            return None

        factors = snapshot["factors"]
        measured = (expected_verdict != "UNVERIFIED"
                    and factors["evaluated_verdict"] == expected_verdict
                    and factors["evidence_basis"] != "NOT_ASSESSED")
        quality = factors["average_quality"] if measured else None
        report = {
            **explanation,
            "assessment_verdict": expected_verdict,
            "confidence_score": snapshot["final_score"],
            "contributing_source_count": factors["contributing_source_count"] if measured else None,
            "average_evidence_quality": quality * 100 if quality is not None else None,
            "source_attribution": None,
        }
        if not measured or "attribution" not in snapshot:
            return report

        source_indexes = _public_source_indexes(sources)
        # Each row represents one counted identity for its role, not one URL.
        # Different identities or different roles may refer to one source card.
        role_label = {
            "FACT": "Supports the claim",
            "FAKE": "Contradicts the claim",
            "MISLEADING": "Establishes context",
            "SATIRE": "Identifies satire origin",
        }[expected_verdict]
        rows = []
        for entry in snapshot["attribution"]:
            contributing = entry["role"] == "CONTRIBUTING"
            rows.append({
                "source_index": source_indexes.get(entry["url"]),
                "relationship": role_label if contributing else "Conflicting evidence",
                "contributes": contributing,
                "quality": entry["quality"] * 100,
                "conflict": None if contributing else "Strong" if entry["quality"] >= 0.80 else "Moderate",
            })
        report["source_attribution"] = rows
        return report
    except Exception:
        logger.debug("Detailed confidence report unavailable", exc_info=True)
        return None
