"""
Claim Matching & Resolution Cache Service
══════════════════════════════════════════
Provides fingerprint computation and claim deduplication logic.

Exact-Match Fingerprinting
  - IMAGE claims: perceptual hash (pHash) with Hamming distance tolerance
  - URL claims: normalized URL → SHA-256
  - TEXT claims: normalized text → SHA-256

When a new claim arrives, we compute its fingerprint and check the database
for existing claims with the same (or near-matching) fingerprint. Cached
human verdicts are exposed only when an attributable adjudication decision
exists; published fact checks remain reusable contextual knowledge.
"""

import hashlib
import re
import logging
from urllib.parse import urlparse, urlunparse, parse_qs, urlencode

from django.db.models import Q
from django.db import transaction
from pgvector.django import CosineDistance

from .embedding_service import generate_embedding
from .knowledge_reuse_service import (
    build_published_fact_check_payload,
    get_published_fact_check_resolution_for_claim,
    get_related_published_fact_check_payloads,
    record_knowledge_reuse,
)
from .adjudication_provenance import get_claim_adjudication_provenance
from .verification.confidence_explanation import build_confidence_explanation
from .organization_public_presence_service import is_public_partner_eligible

logger = logging.getLogger(__name__)


def compute_fingerprint(claim_type, data):
    """
    Compute a canonical fingerprint for a claim based on its type.

    Args:
        claim_type: One of "IMAGE", "URL", "TEXT"
        data: The raw data to fingerprint:
              - IMAGE: the media_hash (pHash hex string)
              - URL: the raw URL string
              - TEXT: the raw claim text

    Returns:
        str: A fingerprint string, or None if data is insufficient.
    """
    if not data:
        return None

    if claim_type == "IMAGE":
        return _fingerprint_image(data)
    elif claim_type == "URL":
        return _fingerprint_url(data)
    elif claim_type == "TEXT":
        return _fingerprint_text(data)
    return None


def _fingerprint_image(media_hash):
    """
    For images, the pHash IS the fingerprint.
    We store it directly so we can do Hamming distance comparisons later.
    """
    if not media_hash or len(media_hash) < 4:
        return None
    return f"img:{media_hash}"


def _fingerprint_url(raw_url):
    """
    Normalize a URL to a canonical form, then hash it.
    Strips: fragments, tracking params (utm_*, fbclid, etc.), trailing slashes.
    Lowercases scheme and host.
    """
    if not raw_url:
        return None

    TRACKING_PARAMS = {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "ref",
        "source",
        "ref_src",
        "ref_url",
    }

    parsed = urlparse(raw_url.strip())
    scheme = (parsed.scheme or "https").lower()
    host = (parsed.hostname or "").lower()
    path = parsed.path.rstrip("/") or "/"

    # Filter out tracking query params
    query_params = parse_qs(parsed.query, keep_blank_values=False)
    filtered = {
        k: v
        for k, v in sorted(query_params.items())
        if k.lower() not in TRACKING_PARAMS
    }
    clean_query = urlencode(filtered, doseq=True)

    normalized = urlunparse((scheme, host, path, "", clean_query, ""))
    url_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]
    return f"url:{url_hash}"


def _fingerprint_text(raw_text):
    """
    Normalize text and hash it for exact-match deduplication.
    Normalization: lowercase, collapse whitespace, strip punctuation.
    """
    if not raw_text or len(raw_text.strip()) < 10:
        return None

    normalized = raw_text.lower().strip()
    # Collapse all whitespace to single spaces
    normalized = re.sub(r"\s+", " ", normalized)
    # Remove common punctuation that varies across copies
    normalized = re.sub(r"[^\w\s]", "", normalized)

    text_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]
    return f"txt:{text_hash}"


def _hamming_distance(hash1, hash2):
    """
    Compute the Hamming distance between two hex-encoded pHash strings.
    Each hex char = 4 bits, so we convert to integers and count differing bits.
    """
    try:
        int1 = int(hash1, 16)
        int2 = int(hash2, 16)
        return bin(int1 ^ int2).count("1")
    except (ValueError, TypeError):
        return 999  # Return large distance on error


def find_semantic_match(
    embedding,
    claim_type="TEXT",
    threshold=0.85,
    allowed_claimability_statuses=None,
):
    """
    Search for a semantically similar claim using cosine distance.
    Returns the best match that has a cosine similarity > threshold.
    Similarity = 1 - CosineDistance. So we look for distance < (1 - threshold).
    """
    from .models import Claim

    if not embedding:
        return None

    max_distance = 1.0 - threshold

    candidates = (
        Claim.objects.exclude(claim_embedding__isnull=True)
        .filter(claim_type=claim_type)
        .annotate(distance=CosineDistance("claim_embedding", embedding))
        .filter(distance__lt=max_distance)
        .prefetch_related("threads")
        .order_by("distance", "-last_updated")
    )
    if allowed_claimability_statuses is not None:
        candidates = candidates.filter(
            claimability_status__in=tuple(allowed_claimability_statuses)
        )

    # Prioritization only: cached verdict -> thread -> any match.
    # get_match_result validates authority before exposing a human verdict.
    resolved = candidates.filter(final_verdict__isnull=False).first()
    if resolved:
        return resolved

    with_thread = candidates.filter(threads__isnull=False).distinct().first()
    if with_thread:
        return with_thread

    # Just return whatever is closest
    return candidates.first()


def find_matching_claim(
    fingerprint,
    claim_type,
    hamming_threshold=5,
    context_text=None,
    semantic_threshold=0.80,
    allow_semantic_fallback=False,
    allowed_claimability_statuses=None,
):
    """
    Search the database for an existing claim that matches the given fingerprint or text.

    Matching logic:
      - For IMAGE claims: exact fingerprint match OR Hamming distance ≤ threshold
      - For URL claims: exact fingerprint match only
      - For TEXT claims: exact fingerprint match OR semantic similarity > threshold

    Returns the best matching Claim object, prioritizing:
      1. Claims with a final_verdict compatibility cache — most recent first
      2. Claims with an active community thread — most recent first
      3. Claims with an AI verdict — most recent first

    The cache affects candidate ordering only. Response construction validates
    authoritative adjudication provenance before exposing a human verdict.

    When allowed_claimability_statuses is provided, only candidates in
    those explicitly assessed states are eligible. This lets verification entry
    points avoid legacy or non-claimable cache reuse without changing unrelated
    matching callers.

    Returns None if no match found.
    """
    from .models import Claim  # Local import to avoid circular dependency

    # --- 1. Exact fingerprint match (all types) ---
    if fingerprint:
        exact_matches = (
            Claim.objects.filter(claim_fingerprint=fingerprint)
            .select_related()
            .prefetch_related("threads")
            .order_by("-last_updated")
        )
        if allowed_claimability_statuses is not None:
            exact_matches = exact_matches.filter(
                claimability_status__in=tuple(allowed_claimability_statuses)
            )

        # Prioritize cached candidates first, then threaded claims, then any.
        # This does not confer adjudication authority on the selected result.
        resolved = exact_matches.filter(final_verdict__isnull=False).first()
        if resolved:
            return resolved

        with_thread = exact_matches.filter(threads__isnull=False).distinct().first()
        if with_thread:
            return with_thread

        any_match = exact_matches.first()
        if any_match:
            return any_match

    # --- 2. Near-match for IMAGE claims (Hamming distance) ---
    if claim_type == "IMAGE" and fingerprint and fingerprint.startswith("img:"):
        incoming_hash = fingerprint[4:]  # Strip "img:" prefix
        image_candidates = (
            Claim.objects.filter(
                claim_type="IMAGE",
                claim_fingerprint__startswith="img:",
            )
            .exclude(claim_fingerprint=fingerprint)
            .prefetch_related("threads")
            .order_by("-last_updated")
        )
        if allowed_claimability_statuses is not None:
            image_candidates = image_candidates.filter(
                claimability_status__in=tuple(allowed_claimability_statuses)
            )

        best_match = None
        best_distance = hamming_threshold + 1

        for candidate in image_candidates[:200]:
            candidate_hash = candidate.claim_fingerprint[4:]
            distance = _hamming_distance(incoming_hash, candidate_hash)
            if distance <= hamming_threshold and distance < best_distance:
                best_distance = distance
                best_match = candidate

        if best_match:
            return best_match

    # --- 3. Semantic similarity match for TEXT/URL claims (Phase 2 Fallback) ---
    # Only applies if we have context_text and didn't find an exact match above
    if allow_semantic_fallback and claim_type in ["TEXT", "URL"] and context_text:
        logger.debug(
            "No exact match found. Generating embedding for semantic check..."
        )
        embedding = generate_embedding(context_text)
        if embedding:
            semantic_match = find_semantic_match(
                embedding,
                claim_type,
                semantic_threshold,
                allowed_claimability_statuses=allowed_claimability_statuses,
            )
            if semantic_match:
                logger.debug("Semantic match found.")
                return semantic_match
            else:
                logger.debug("No semantic match found above threshold.")

    return None


def get_match_result(
    matched_claim,
    *,
    triggered_by=None,
    record_reuse=False,
    query_text=None,
):
    """
    Format a claim-cache result.

    When an authoritative published
    OfficialFactCheck exists, public-facing
    content comes from that publication rather
    than legacy Thread moderator notes.
    """

    if not matched_claim:
        return None

    from .models import (
        ClaimFactCheckReference,
        KnowledgeReuseEvent,
    )

    threads = list(
        matched_claim.threads.exclude(status="REJECTED").order_by("-created_at")
    )

    active_thread = threads[0] if threads else None

    sources = []
    moderator_notes = None
    official_fact_check = None
    related_fact_checks = []
    adjudication_review = None
    resolution_source = None

    adjudication_provenance = get_claim_adjudication_provenance(matched_claim)

    effective_verdict = (
        adjudication_provenance["verdict"] or matched_claim.ai_verdict
    )

    summary = matched_claim.ai_summary

    source_type = matched_claim.source_type

    source_url = matched_claim.top_verdict_source or matched_claim.source_link

    # =====================================
    # 1. AUTHORITATIVE RESOLVED CLAIM
    # =====================================

    published_match = get_published_fact_check_resolution_for_claim(matched_claim)
    published_fact_check = published_match.fact_check if published_match else None
    is_reference_resolution = bool(
        published_match
        and published_match.match_method in (
            ClaimFactCheckReference.MatchMethod.EXACT_CANONICAL,
            ClaimFactCheckReference.MatchMethod.EQUIVALENT_CLAIM,
        )
    )

    if published_fact_check or adjudication_provenance["is_attributable"]:
        match_type = "resolved"

        if published_fact_check:
            official_fact_check = build_published_fact_check_payload(published_match)

            # Public-facing truth comes from
            # the approved publication.
            effective_verdict = published_fact_check.verdict

            summary = published_fact_check.summary

            resolution_source = "OFFICIAL_FACT_CHECK"

            source_type = "TruthLens Published Fact Check"

            published_sources = official_fact_check.get(
                "sources",
                [],
            )

            sources = [
                source["url"]
                for source in published_sources
                if (isinstance(source, dict) and source.get("url"))
            ]

            if sources:
                source_url = sources[0]
            elif is_reference_resolution:
                source_url = None

            # Material user-facing reuse is
            # recorded only when the caller
            # explicitly says this response
            # was actually served.
            if record_reuse:
                try:
                    with transaction.atomic():
                        record_knowledge_reuse(
                            fact_check=(published_fact_check),
                            reuse_type=(KnowledgeReuseEvent.ReuseType.USER_RESPONSE),
                            match_method=(KnowledgeReuseEvent.MatchMethod.CLAIM_CACHE),
                            target_claim=(matched_claim),
                            triggered_by=(triggered_by),
                            query_text=(query_text),
                            metadata={
                                "source": ("CLAIM_CACHE"),
                            },
                        )

                except Exception as error:
                    # Analytics must never
                    # suppress a valid cached
                    # user response.
                    logger.warning(
                        "Failed to record " "user-facing knowledge " "reuse: %s",
                        error,
                    )

        else:
            # The Claim has an attributable human adjudication but no
            # published article. Expose the decision rationale as the
            # human-facing explanation while keeping the earlier AI summary
            # separate for audit/history surfaces.
            decision = adjudication_provenance.get("decision")
            public_organization = None
            rationale = None

            if decision is not None:
                rationale = (decision.rationale or "").strip() or None
                organization = decision.organization
                if (
                    organization is not None
                    and is_public_partner_eligible(organization)
                ):
                    public_organization = {
                        "id": str(organization.id),
                        "name": organization.name,
                        "slug": organization.slug,
                    }

            adjudication_review = {
                "rationale": rationale,
                "organization": public_organization,
            }
            resolution_source = "ADJUDICATION"

    # =====================================
    # 2. ACTIVE COMMUNITY DISCUSSION
    # =====================================

    elif active_thread:
        match_type = "has_thread"

        resolution_source = "COMMUNITY_THREAD"

    # =====================================
    # 3. AI-ONLY RESULT
    # =====================================

    elif matched_claim.ai_verdict:
        match_type = "has_verdict"

        resolution_source = "AI"

    else:
        match_type = "no_verdict"

    # =====================================
    # 4. SOURCE FALLBACK
    # =====================================

    if not is_reference_resolution and not sources and active_thread:
        verified_evidence = active_thread.evidence_submissions.filter(
            evidence_status="VERIFIED"
        )[:3]

        sources = [
            evidence.evidence_url
            for evidence in verified_evidence
            if getattr(
                evidence,
                "evidence_url",
                None,
            )
        ]

    if (
        not is_reference_resolution
        and not sources
        and matched_claim.ai_sources
    ):
        # Preserve the existing AI-source
        # response structure for compatibility.
        sources = matched_claim.ai_sources

    elif (
        not is_reference_resolution
        and not sources
        and matched_claim.top_verdict_source
    ):
        sources = [matched_claim.top_verdict_source]

    if effective_verdict and resolution_source != "OFFICIAL_FACT_CHECK":
        related_fact_checks = get_related_published_fact_check_payloads(matched_claim)

    explanation = None
    if (resolution_source in {"AI", "COMMUNITY_THREAD"}
            and not adjudication_provenance["verdict"]
            and effective_verdict == matched_claim.ai_verdict):
        explanation = build_confidence_explanation(
            getattr(matched_claim, "confidence_breakdown", None),
            expected_score=matched_claim.consensus_score,
            expected_verdict=matched_claim.ai_verdict,
        )

    return {
        **({"confidence_explanation": explanation} if explanation is not None else {}),
        "match_type": match_type,
        "claim_id": str(matched_claim.id),
        "claim_type": (matched_claim.claim_type),
        "verdict": effective_verdict,
        "ai_verdict": (matched_claim.ai_verdict),
        "final_verdict": (adjudication_provenance["verdict"]),
        "summary": summary,
        "confidence_score": (matched_claim.consensus_score),
        "source_type": source_type,
        "source_url": source_url,
        "sources": sources,
        "is_ai_generated": (matched_claim.is_ai_generated),
        "thread_id": (str(active_thread.id) if active_thread else None),
        "thread_status": (active_thread.status if active_thread else None),
        # Kept temporarily for response
        # compatibility, but public published
        # results no longer expose internal
        # moderator notes.
        "moderator_notes": (moderator_notes),
        "score_context": (matched_claim.score_context),
        "resolution_source": (resolution_source),
        "adjudication_review": adjudication_review,
        "official_fact_check": (official_fact_check),
        "related_fact_checks": related_fact_checks,
    }
