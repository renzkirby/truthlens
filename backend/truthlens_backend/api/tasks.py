from celery import shared_task
from concurrent.futures import ThreadPoolExecutor
import math
import os
import logging
import time
import requests
import base64
from numbers import Number
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone
from .knowledge_reuse_service import (
    find_exact_canonical_published_fact_check,
    record_authoritative_claim_fact_check_reference,
    record_equivalent_claim_fact_check_reference,
)
from .ocr_service import OCRProviderUnavailableError, extract_text_from_image
from .services import (
    ClaimGateError,
    LLMProviderUnavailableError,
    OFFICIAL_FACT_CHECK_RESOLUTION_FAKE_CONFLICT,
    OFFICIAL_FACT_CHECK_RESOLUTION_NONE,
    OFFICIAL_FACT_CHECK_RESOLUTION_SATIRE,
    assess_fact_check_proposition_coverage,
    extract_persisted_fact_check_claim_rating,
    llm_provider_scope,
    process_image,
    clean_ocr_text,
    can_rescue_direct_text_insufficient_context,
    inspect_direct_text_claim_fidelity,
    clean_extracted_text,
    extract_search_query,
    extract_source_bounded_noneditable_claim,
    evaluate_claim_with_persisted_evidence,
    evaluate_image_claim_with_gfc,
    evaluate_image_claim_with_tavily,
    evaluate_url_claim_with_gfc,
    evaluate_url_claim_with_tavily,
    detect_ai_image,
    search_official_vault,
    validate_public_url,
    check_url_threat_reputation,
)
from .models import (
    Claim,
    EvidenceSubmission,
    OfficialFactCheck,
    UserProfile,
    VerificationEvidence,
    VerificationRun,
)
from .trust_service import recompute_user_trust_score
from .url_safety import UrlPreviewFetchError, fetch_url_preview_metadata
from .verification.evidence_assessment import (
    assess_reasoning_evidence_batch_against_claim,
)
from .verification.evidence_dossier import (
    filter_reasoning_evidence_dossier_by_role,
    filter_reasoning_evidence_dossier_by_roles,
    load_reasoning_evidence_dossier_for_run,
    render_reasoning_evidence_dossier,
    render_compact_reasoning_evidence_dossier,
    render_shared_metadata_reasoning_evidence_dossier,
)
from .verification.confidence_trace import reuse_snapshot
from .verification.confidence_capture import (
    confidence_capture_scope, capture_origin, capture_guard, finalize_result_trace,
)
from .verification.confidence_policy import (
    calibrate_verdict_confidence,
    enforce_decisive_evidence_support,
    enforce_noneditable_fallback_evidence_support,
)
from .verification.cloudflare_pilot import (
    PILOT_MAX_INPUT_CHARS,
    cloudflare_pilot_enabled,
)
from .verification.evidence_presentation import persisted_evidence_source_previews
from .verification.evidence_enrichment import persist_evidence_assessments_batch
from .verification.ingestion import ingest_raw_evidence
from .verification.linking import (
    link_evidence_sources_to_run,
    record_retrieval_provenance,
)
from .verification.providers.google_fact_check import (
    GoogleFactCheckProvider,
    PROVIDER_NAME as GFC_PROVIDER_NAME,
)
from .verification.providers.tavily import (
    EXTRACT_PROVIDER_NAME as TAVILY_EXTRACT_PROVIDER_NAME,
    PROVIDER_NAME as TAVILY_PROVIDER_NAME,
    TavilyProvider,
)
from .verification.runs import (
    InvalidVerificationRunTransition,
    abstain_verification_run,
    cancel_verification_run,
    complete_verification_run,
    create_verification_run,
    fail_verification_run,
    has_current_completed_verification_run,
    start_verification_run,
    update_verification_progress,
    verification_cancellation_requested,
)
from .verification.telemetry import (
    bind_verification_run,
    discard_current_verification_telemetry,
    record_pipeline_stage,
    verification_telemetry_scope,
)

logger = logging.getLogger(__name__)


class ClaimPersistenceError(RuntimeError):
    """Raised when automated analysis cannot be persisted to a Claim."""


class EvidenceRetrievalUnavailableError(RuntimeError):
    """Required evidence retrieval failed before verification could complete."""


def _official_rating_policy_has_signal(official_rating_policy):
    return bool(
        isinstance(official_rating_policy, dict)
        and (
            official_rating_policy.get("resolution")
            != OFFICIAL_FACT_CHECK_RESOLUTION_NONE
            or official_rating_policy.get("misleading_evidence_ids")
        )
    )


def _requires_structured_misleading_enrichment(
    official_rating_policy,
    *,
    gfc_terminally_sufficient,
):
    """Defer only strict structured-Misleading signals that require web context."""
    return bool(
        isinstance(official_rating_policy, dict)
        and official_rating_policy.get("misleading_evidence_ids")
        and not gfc_terminally_sufficient
    )


def _set_claimability_status(claim_id, status):
    """Persist input claimability without mutating verdict or evidence state."""
    if status not in Claim.ClaimabilityStatus.values:
        raise ValueError("Unsupported claimability status")
    Claim.objects.filter(pk=claim_id).update(claimability_status=status)


def _schedule_subject_classification(claim_id):
    """Best effort: never turn a classification outage into a fact-check failure."""
    try:
        from .investigation_classifier import dispatch_classification_after_text_save
        dispatch_classification_after_text_save(claim_id)
    except Exception:
        logger.exception(
            "Could not schedule optional subject classification for claim %s",
            claim_id,
        )


def _persist_subject_classification_input(claim_id, context_text):
    """Persist stable normalized claim text and queue classification early.

    Factual verification continues immediately; classification is a separate
    Celery job and never blocks or changes the verdict path.
    """
    from .investigation_classifier import classification_mode

    if classification_mode() == "off" or not isinstance(context_text, str):
        return False
    normalized_text = context_text.strip()
    if normalized_text in {
        "",
        "OUT_OF_SCOPE",
        "INSUFFICIENT_CONTEXT",
    }:
        return False

    try:
        with transaction.atomic():
            claim = Claim.objects.select_for_update().filter(pk=claim_id).first()
            if claim is None:
                return False
            if claim.context_text != normalized_text:
                claim.context_text = normalized_text
                claim.save(update_fields=["context_text", "last_updated"])
            _schedule_subject_classification(claim.pk)
        return True
    except Exception:
        logger.exception(
            "Could not persist early subject-classification input for claim %s",
            claim_id,
        )
        return False


def _normalized_claim_identity(value):
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).casefold()


def _resolve_official_fact_check_rating_policy(
    claim_text,
    evidence_groups,
    *,
    coverage=None,
):
    """Resolve high-precision ClaimReview rating signals from one match decision.

    Exact normalized claim text is deterministic. Semantic equivalence is taken
    only from the proposition-coverage classifier that already controls whether
    GFC may terminate verification. This avoids two independent LLM match
    decisions disagreeing about the same reviewed claim.

    SATIRE remains the only deterministic single-rating resolution. Misleading
    remains a contextual signal that opens evidence-bound arbitration; it never
    directly sets the TruthLens verdict.
    """
    empty_policy = {
        "resolution": OFFICIAL_FACT_CHECK_RESOLUTION_NONE,
        "satire_evidence_ids": (),
        "misleading_evidence_ids": (),
        "false_evidence_ids": (),
    }
    records = []
    for group in evidence_groups:
        for item in getattr(group, "evidence", ()):
            if (
                getattr(item, "provider", None) != GFC_PROVIDER_NAME
                or getattr(item, "source_type", None) != "FACT_CHECK"
                or getattr(item, "evidence_role", None)
                != VerificationEvidence.EvidenceRole.FACT_CHECK
            ):
                continue
            parsed = extract_persisted_fact_check_claim_rating(
                getattr(item, "content", None)
            )
            if parsed is None:
                continue
            evidence_link_id = getattr(item, "evidence_link_id", None)
            if evidence_link_id is None:
                continue
            records.append({
                **parsed,
                "evidence_link_id": str(evidence_link_id),
            })

    # Recognized structured ratings remain routing/provenance signals only.
    # FALSE alone never determines the TruthLens verdict, but preserving its
    # evidence ID prevents later provenance logic from erasing an equivalent
    # factual contradiction. Unknown publisher labels remain ordinary evidence.
    if not any(
        record["rating_kind"] in {"SATIRE", "MISLEADING", "FALSE"}
        for record in records
    ):
        return empty_policy

    coverage_relationships = {}
    if isinstance(coverage, dict):
        for row in coverage.get("candidates", ()):
            if not isinstance(row, dict):
                continue
            reviewed_claim = _normalized_claim_identity(row.get("reviewed_claim"))
            relationship = row.get("relationship")
            if reviewed_claim and relationship in {
                "EQUIVALENT_OR_COVERS",
                "PARTIAL_OR_RELATED",
                "DIFFERENT",
                "UNDETERMINED",
            }:
                coverage_relationships[reviewed_claim] = relationship

    submitted_identity = _normalized_claim_identity(claim_text)

    def equivalent(reviewed_claim):
        identity = _normalized_claim_identity(reviewed_claim)
        if not identity:
            return False
        if identity == submitted_identity:
            return True
        relationship = coverage_relationships.get(identity)
        if relationship == "EQUIVALENT_OR_COVERS":
            return True
        if relationship == "UNDETERMINED":
            return None
        return False

    equivalent_signal_records = []
    for record in records:
        if record["rating_kind"] not in {"SATIRE", "MISLEADING", "FALSE"}:
            continue
        match = equivalent(record["claim_text"])
        if match is None:
            return empty_policy
        if match:
            equivalent_signal_records.append(record)

    if not equivalent_signal_records:
        return empty_policy

    # Once a supported rating is equivalent, inspect other reviews of the same
    # proposition. Equivalent unknown/conflicting ratings prevent a publisher
    # label from becoming an automated control signal.
    equivalent_records = list(equivalent_signal_records)
    signal_ids = {
        record["evidence_link_id"] for record in equivalent_signal_records
    }
    for record in records:
        if record["evidence_link_id"] in signal_ids:
            continue
        match = equivalent(record["claim_text"])
        if match is None:
            return empty_policy
        if match:
            equivalent_records.append(record)

    equivalent_kinds = {record["rating_kind"] for record in equivalent_records}
    equivalent_satire = [
        record for record in equivalent_records
        if record["rating_kind"] == "SATIRE"
    ]
    equivalent_misleading = [
        record for record in equivalent_records
        if record["rating_kind"] == "MISLEADING"
    ]
    equivalent_false = [
        record for record in equivalent_records
        if record["rating_kind"] == "FALSE"
    ]

    # Preserve the existing SATIRE + explicit FALSE conflict policy. Any extra
    # equivalent rating makes the publisher signals non-deterministic.
    if equivalent_satire:
        if equivalent_kinds == {"SATIRE"}:
            return {
                "resolution": OFFICIAL_FACT_CHECK_RESOLUTION_SATIRE,
                "satire_evidence_ids": tuple(
                    item["evidence_link_id"] for item in equivalent_satire
                ),
                "misleading_evidence_ids": (),
                "false_evidence_ids": (),
            }
        if equivalent_kinds == {"SATIRE", "FALSE"}:
            return {
                "resolution": OFFICIAL_FACT_CHECK_RESOLUTION_FAKE_CONFLICT,
                "satire_evidence_ids": tuple(
                    item["evidence_link_id"] for item in equivalent_satire
                ),
                "misleading_evidence_ids": (),
                "false_evidence_ids": tuple(
                    item["evidence_link_id"] for item in equivalent_false
                ),
            }
        return empty_policy

    # Misleading is never a deterministic verdict. FALSE and MISLEADING are
    # publisher taxonomies, not contradictory facts, so preserve both signals
    # and let the evidence-bound relationship audit decide whether the core is
    # fabricated or a genuine substrate is materially misdescribed. Unknown
    # labels or SATIRE/MISLEADING mixtures still fail closed to ordinary evidence.
    if equivalent_misleading and equivalent_kinds in (
        {"MISLEADING"},
        {"MISLEADING", "FALSE"},
    ):
        return {
            "resolution": OFFICIAL_FACT_CHECK_RESOLUTION_NONE,
            "satire_evidence_ids": (),
            "misleading_evidence_ids": tuple(
                item["evidence_link_id"] for item in equivalent_misleading
            ),
            "false_evidence_ids": tuple(
                item["evidence_link_id"] for item in equivalent_false
            ),
        }

    if equivalent_false and equivalent_kinds == {"FALSE"}:
        return {
            "resolution": OFFICIAL_FACT_CHECK_RESOLUTION_NONE,
            "satire_evidence_ids": (),
            "misleading_evidence_ids": (),
            "false_evidence_ids": tuple(
                item["evidence_link_id"] for item in equivalent_false
            ),
        }

    return empty_policy


def _evaluate_persisted_with_official_rating_policy(
    claim_text,
    evidence_context,
    article_stance,
    official_rating_policy,
    *,
    evidence_groups=(),
):
    """Preserve legacy evaluator call shapes while forwarding new FALSE metadata."""
    resolution = official_rating_policy["resolution"]
    satire_ids = official_rating_policy["satire_evidence_ids"]
    misleading_ids = official_rating_policy["misleading_evidence_ids"]
    false_ids = official_rating_policy.get("false_evidence_ids", ())

    # Keep the established positional contracts for existing NONE, SATIRE and
    # structured-Misleading paths. FALSE metadata is additive and keyword-only;
    # it is forwarded only when the new v1.4.17 provenance safeguard needs it.
    extra_kwargs = {"evidence_groups": evidence_groups}
    if false_ids and resolution == OFFICIAL_FACT_CHECK_RESOLUTION_NONE:
        extra_kwargs["official_false_evidence_ids"] = false_ids

    if misleading_ids:
        return evaluate_claim_with_persisted_evidence(
            claim_text,
            evidence_context,
            article_stance,
            resolution,
            satire_ids,
            misleading_ids,
            **extra_kwargs,
        )
    if resolution == OFFICIAL_FACT_CHECK_RESOLUTION_NONE:
        return evaluate_claim_with_persisted_evidence(
            claim_text,
            evidence_context,
            article_stance,
            **extra_kwargs,
        )
    return evaluate_claim_with_persisted_evidence(
        claim_text,
        evidence_context,
        article_stance,
        resolution,
        satire_ids,
        evidence_groups=evidence_groups,
    )


def _render_bounded_persisted_evidence_context(groups, claim_text, stance):
    """Use original dossier unchanged unless dev pilot exceeds its input cap.

    Compact and shared-metadata representations retain every original evidence
    content byte-for-byte, without dropping sources or contradictory items.
    If even the compact presentation does not fit, fail closed and never
    send a selectively truncated dossier to Gemini, Groq or Cloudflare.
    """
    evidence_context = render_reasoning_evidence_dossier(
        groups,
        include_evidence_link_ids=True,
    )
    if not evidence_context or not cloudflare_pilot_enabled(
        "persisted_evidence_evaluation"
    ):
        return evidence_context

    # Under the universal hierarchy, Cloudflare's input cap is provider-specific.
    # Preserve the full evidence dossier here; the router may skip Llama locally
    # and still pass the unchanged request to Groq.
    from .verification.provider_hierarchy import universal_hierarchy_enabled
    if universal_hierarchy_enabled():
        return evidence_context

    from .services import build_persisted_evidence_prompt

    def prompt_size(context):
        system, user = build_persisted_evidence_prompt(
            claim_text, context, stance,
        )
        return len(system) + len(user)

    original_chars = prompt_size(evidence_context)
    if original_chars <= PILOT_MAX_INPUT_CHARS:
        return evidence_context
    try:
        compact_context = render_compact_reasoning_evidence_dossier(
            groups,
            include_evidence_link_ids=True,
        )
    except (TypeError, ValueError):
        logger.warning("PERSISTED_EVIDENCE_COMPACT_UNAVAILABLE")
        raise LLMProviderUnavailableError(
            "The persisted evidence dossier cannot be safely represented "
            "within the development evaluator budget."
        ) from None
    compact_chars = prompt_size(compact_context)
    if compact_chars <= PILOT_MAX_INPUT_CHARS:
        logger.info(
            "PERSISTED_EVIDENCE_COMPACT original_chars=%s compact_chars=%s "
            "group_count=%s",
            original_chars,
            compact_chars,
            len(groups),
        )
        return compact_context

    try:
        shared_context = render_shared_metadata_reasoning_evidence_dossier(
            groups,
            include_evidence_link_ids=True,
        )
    except (TypeError, ValueError):
        logger.warning("PERSISTED_EVIDENCE_SHARED_METADATA_UNAVAILABLE")
        raise LLMProviderUnavailableError(
            "The persisted evidence dossier cannot be safely represented "
            "within the development evaluator budget."
        ) from None
    shared_chars = prompt_size(shared_context)
    if shared_chars <= PILOT_MAX_INPUT_CHARS:
        logger.info(
            "PERSISTED_EVIDENCE_SHARED_METADATA original_chars=%s "
            "compact_chars=%s shared_chars=%s group_count=%s",
            original_chars,
            compact_chars,
            shared_chars,
            len(groups),
        )
        return shared_context

    logger.warning(
        "PERSISTED_EVIDENCE_OVERSIZE original_chars=%s compact_chars=%s "
        "shared_chars=%s limit_chars=%s",
        original_chars,
        compact_chars,
        shared_chars,
        PILOT_MAX_INPUT_CHARS,
    )
    raise LLMProviderUnavailableError(
        "The persisted evidence dossier exceeds the development evaluator "
        "input budget without dropping source material."
    )


def _resolve_exact_published_claim(
    claim, cleaned_claim, *, schedule_classification=True,
):
    """Resolve cleaned factual text without storing AI/human verdict copies."""
    if claim is None:
        return False
    try:
        match = find_exact_canonical_published_fact_check(cleaned_claim)
        if match is None:
            return False
        with transaction.atomic():
            reference = record_authoritative_claim_fact_check_reference(
                target_claim=claim,
                fact_check=match.fact_check,
                query_text=cleaned_claim,
            )
            if reference is None:
                return False
            claim.context_text = cleaned_claim
            claim.claimability_status = Claim.ClaimabilityStatus.CLAIMABLE
            claim.save(
                update_fields=[
                    "context_text",
                    "claimability_status",
                    "last_updated",
                ]
            )
            if schedule_classification:
                # Fallback for authority paths reached before normal ClaimGate
                # normalization/early dispatch.
                _schedule_subject_classification(claim.pk)
    except Exception as exc:
        raise ClaimPersistenceError(
            f"Published resolution persistence failed for claim {claim.pk}."
        ) from exc
    return True


def _resolve_equivalent_published_claim(
    claim, cleaned_claim, vault_match, *, schedule_classification=True,
):
    """A Vault candidate only opens the strict multi-candidate authority gate."""
    if claim is None or not vault_match:
        return False
    try:
        # The recorder independently considers the bounded plausible publication
        # set and only writes authority when exactly one publication is equivalent.
        with transaction.atomic():
            reference = record_equivalent_claim_fact_check_reference(
                target_claim=claim,
                query_text=cleaned_claim,
            )
            if reference is None:
                return False
            claim.context_text = cleaned_claim
            claim.claimability_status = Claim.ClaimabilityStatus.CLAIMABLE
            claim.save(
                update_fields=[
                    "context_text",
                    "claimability_status",
                    "last_updated",
                ]
            )
            if schedule_classification:
                # Fallback for authority paths reached before normal ClaimGate
                # normalization/early dispatch.
                _schedule_subject_classification(claim.pk)
    except LLMProviderUnavailableError:
        raise
    except Exception as exc:
        raise ClaimPersistenceError(
            f"Published equivalence resolution failed for claim {claim.pk}."
        ) from exc
    return True


def _record_related_published_claim(claim, query_text, vault_match):
    """Schedule optional validated context only after primary analysis is saved."""
    if claim is None or not vault_match:
        return
    try:
        from .verification.relatedness import schedule_relatedness
        with transaction.atomic():
            schedule_relatedness(
                claim.pk, query_text, vault_match,
                expected_updated_at=claim.last_updated,
            )
    except Exception:
        # Optional context never changes or prevents the primary verdict.
        logger.warning("RELATED_CONTEXT outcome=scheduling_unavailable")


def _reuse_second_chance_ai_analysis(
    matched_claim, claim_id, *, schedule_classification=True,
):
    """Reuse prior automated analysis without conferring human authority."""
    logger.info(
        "Second-chance deduplication hit! OCR text matches existing claim %s ",
        matched_claim.id,
    )

    try:
        current_claim = Claim.objects.get(id=claim_id)
        current_claim.ai_verdict = matched_claim.ai_verdict
        current_claim.ai_summary = matched_claim.ai_summary
        current_claim.consensus_score = matched_claim.consensus_score
        current_claim.confidence_breakdown = reuse_snapshot(
            getattr(matched_claim, "confidence_breakdown", None),
            expected_score=matched_claim.consensus_score,
            expected_verdict=matched_claim.ai_verdict,
        )
        current_claim.source_type = matched_claim.source_type
        current_claim.source_link = matched_claim.source_link
        current_claim.top_verdict_source = matched_claim.top_verdict_source
        current_claim.ai_sources = matched_claim.ai_sources
        current_claim.is_ai_generated = matched_claim.is_ai_generated
        current_claim.score_context = (
            "This result was matched from a prior analysis of the same claim."
        )
        # Cached analysis replaces the primary result too; any earlier
        # optional relatedness binding must not survive this change.
        invalidate_related = current_claim.claim_type in {
            Claim.ClaimType.IMAGE, Claim.ClaimType.URL,
        }
        if invalidate_related:
            current_claim.relatedness_context = {}
            current_claim.relatedness_decision = None
        current_claim.save(
            update_fields=[
                "ai_verdict",
                "ai_summary",
                "consensus_score",
                "confidence_breakdown",
                "source_type",
                "source_link",
                "top_verdict_source",
                "ai_sources",
                "is_ai_generated",
                "score_context",
                "last_updated",
            ] + (["relatedness_context", "relatedness_decision"] if invalidate_related else [])
        )
        if schedule_classification:
            # Fallback for reuse paths reached before ClaimGate normalization.
            _schedule_subject_classification(current_claim.pk)
    except Claim.DoesNotExist:
        pass

    return matched_claim.ai_verdict


def _float_env(name, default):
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        return float(raw_value)
    except ValueError:
        logger.warning(
            "Invalid %s value '%s'; using default %.2f", name, raw_value, default
        )
        return default


DEFAULT_HTTP_TIMEOUT_SEC = _float_env("DEFAULT_HTTP_TIMEOUT_SEC", 12.0)
SUPABASE_MEDIA_FETCH_TIMEOUT_SEC = _float_env("SUPABASE_MEDIA_FETCH_TIMEOUT_SEC", 15.0)
GFC_HTTP_TIMEOUT_SEC = _float_env("GFC_HTTP_TIMEOUT_SEC", DEFAULT_HTTP_TIMEOUT_SEC)
TAVILY_EXTRACT_TIMEOUT_SEC = _float_env("TAVILY_EXTRACT_TIMEOUT_SEC", 20.0)


def _apply_noneditable_fallback_verdict_policy(
    verdict_result,
    evidence_groups,
    *,
    fallback_active,
    required_anchor_tokens=(),
    assertion_complete=True,
):
    """Require assessed evidence before a context-limited IMAGE/URL conclusion."""
    if not fallback_active:
        return verdict_result
    return enforce_noneditable_fallback_evidence_support(
        verdict_result,
        evidence_groups or (),
        required_anchor_tokens=required_anchor_tokens,
        assertion_complete=assertion_complete,
    )


def _save_context_limited_unverified(claim_id, source_text, *, source_kind):
    """Persist a non-editable fallback abstention without exposing More Context."""
    excerpt = " ".join(str(source_text or "").split())[:1000]
    _set_claimability_status(
        claim_id,
        Claim.ClaimabilityStatus.CLAIMABLE,
    )
    _save_claim(
        claim_id,
        capture_origin({
            "reasoning": (
                "The submitted content contains an in-scope factual assertion, "
                "but a source-bounded claim/query could not be formed without "
                "adding material context absent from the submission."
            ),
            "verdict": "UNVERIFIED",
            "summary": (
                "The submitted content could not be verified because the available "
                "context was not specific enough to support a safe evidence search."
            ),
            "confidence_score": 0,
            "score_context": (
                "No safe source-bounded retrieval query was available for verification."
            ),
        }, "FALLBACK_ZERO", "CONTEXT_LIMITED"),
        "Context-Limited Verification",
        excerpt or f"{source_kind.title()} content with unresolved context",
        [],
    )


def _claim_gate_retrieval_queries(cleaned):
    if not isinstance(cleaned, dict):
        return []

    candidates = [cleaned.get("search_query")]
    search_queries = cleaned.get("search_queries")
    if isinstance(search_queries, list):
        candidates.extend(search_queries)

    normalized_queries = []
    seen_queries = set()
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue

        query = " ".join(candidate.split())
        if not query:
            continue

        identity = query.casefold()
        if identity in seen_queries:
            continue

        seen_queries.add(identity)
        normalized_queries.append(query)
        if len(normalized_queries) >= 3:
            break

    return normalized_queries


def _retrieve_and_ingest_gfc(
    search_query,
    claim_id,
    *,
    stage_prefix="",
    verification_run=None,
    retrieval_query_index=0,
):
    """
    Retrieve Google Fact Check data once and persist the parsed
    evidence without making a second provider request.

    Evidence persistence is best-effort during runtime wiring:
    a persistence failure must not discard otherwise usable GFC
    data or change the existing verdict path.
    """

    provider = GoogleFactCheckProvider(
        timeout=GFC_HTTP_TIMEOUT_SEC,
    )

    payload, raw_evidence_items = provider.search_with_payload(
        search_query,
        limit=5,
    )

    ingestion_started_at = time.perf_counter()
    stage_name = f"{stage_prefix}gfc_evidence_ingestion"

    try:
        evidence_sources = ingest_raw_evidence(raw_evidence_items)

        _log_stage(
            claim_id,
            stage_name,
            ingestion_started_at,
            evidence_sources=len(evidence_sources),
        )

    except Exception as exc:
        _log_stage(
            claim_id,
            f"{stage_name}_failed",
            ingestion_started_at,
            error=str(exc)[:120],
        )

        logger.error(
            "GFC evidence ingestion failed " "for claim %s: %s",
            claim_id,
            exc,
        )
    else:
        if verification_run is not None:
            linking_started_at = time.perf_counter()
            linking_stage = f"{stage_prefix}gfc_evidence_linking"
            try:
                links = link_evidence_sources_to_run(
                    verification_run,
                    evidence_sources,
                    evidence_role=VerificationEvidence.EvidenceRole.FACT_CHECK,
                )
                _log_stage(
                    claim_id,
                    linking_stage,
                    linking_started_at,
                    verification_run_id=verification_run.pk,
                    evidence_links=len(links),
                )
            except Exception as exc:
                _log_stage(
                    claim_id,
                    f"{linking_stage}_failed",
                    linking_started_at,
                    verification_run_id=verification_run.pk,
                    error=str(exc)[:120],
                )
                logger.error(
                    "GFC evidence linking failed for claim %s, run %s: %s",
                    claim_id,
                    verification_run.pk,
                    exc,
                )
            else:
                provenance_started_at = time.perf_counter()
                provenance_stage = f"{stage_prefix}gfc_retrieval_provenance"
                try:
                    record_retrieval_provenance(
                        links,
                        provider=GFC_PROVIDER_NAME,
                        query=search_query,
                        query_index=retrieval_query_index,
                    )
                except Exception as exc:
                    error_label = type(exc).__name__
                    _log_stage(
                        claim_id,
                        f"{provenance_stage}_failed",
                        provenance_started_at,
                        verification_run_id=verification_run.pk,
                        error=error_label,
                    )
                    logger.error(
                        "GFC retrieval provenance failed for claim %s, "
                        "run %s (error=%s).",
                        claim_id,
                        verification_run.pk,
                        error_label,
                    )

    return payload


def _retrieve_and_ingest_gfc_queries(
    search_queries,
    claim_id,
    *,
    stage_prefix="",
    verification_run=None,
):
    last_payload = {}
    for query_index, search_query in enumerate(search_queries[:3]):
        bridge_kwargs = {"verification_run": verification_run}
        if stage_prefix:
            bridge_kwargs["stage_prefix"] = stage_prefix
        if query_index:
            bridge_kwargs["retrieval_query_index"] = query_index
        payload = _retrieve_and_ingest_gfc(
            search_query,
            claim_id,
            **bridge_kwargs,
        )
        last_payload = payload
        if payload.get("claims", []):
            return payload

    return last_payload


def _retrieve_tavily(search_query):
    """Retrieve Tavily evidence without performing Django persistence."""
    provider = TavilyProvider(timeout=DEFAULT_HTTP_TIMEOUT_SEC)
    return provider.search_with_payload(search_query, limit=5)


def _persist_tavily_retrieval(
    search_query,
    claim_id,
    payload,
    raw_evidence_items,
    *,
    stage_prefix="",
    verification_run=None,
    retrieval_query_index=0,
):
    ingestion_started_at = time.perf_counter()
    try:
        evidence_sources = ingest_raw_evidence(raw_evidence_items)
    except Exception as exc:
        _log_stage(
            claim_id,
            f"{stage_prefix}tavily_evidence_ingestion_failed",
            ingestion_started_at,
            error=str(exc)[:120],
        )
        logger.error(
            "Tavily evidence ingestion failed for claim %s: %s",
            claim_id,
            exc,
        )
    else:
        _log_stage(
            claim_id,
            f"{stage_prefix}tavily_evidence_ingestion",
            ingestion_started_at,
            evidence_sources=len(evidence_sources),
        )

        if verification_run is not None:
            linking_started_at = time.perf_counter()
            linking_stage = f"{stage_prefix}tavily_evidence_linking"
            try:
                links = link_evidence_sources_to_run(
                    verification_run,
                    evidence_sources,
                    evidence_role=VerificationEvidence.EvidenceRole.SECONDARY,
                )
                _log_stage(
                    claim_id,
                    linking_stage,
                    linking_started_at,
                    verification_run_id=verification_run.pk,
                    evidence_links=len(links),
                )
            except Exception as exc:
                _log_stage(
                    claim_id,
                    f"{linking_stage}_failed",
                    linking_started_at,
                    verification_run_id=verification_run.pk,
                    error=str(exc)[:120],
                )
                logger.error(
                    "Tavily evidence linking failed for claim %s, run %s: %s",
                    claim_id,
                    verification_run.pk,
                    exc,
                )
            else:
                provenance_started_at = time.perf_counter()
                provenance_stage = f"{stage_prefix}tavily_retrieval_provenance"
                try:
                    record_retrieval_provenance(
                        links,
                        provider=TAVILY_PROVIDER_NAME,
                        query=search_query,
                        query_index=retrieval_query_index,
                    )
                except Exception as exc:
                    error_label = type(exc).__name__
                    _log_stage(
                        claim_id,
                        f"{provenance_stage}_failed",
                        provenance_started_at,
                        verification_run_id=verification_run.pk,
                        error=error_label,
                    )
                    logger.error(
                        "Tavily retrieval provenance failed for claim %s, "
                        "run %s (error=%s).",
                        claim_id,
                        verification_run.pk,
                        error_label,
                    )

    return payload


def _retrieve_and_ingest_tavily(
    search_query,
    claim_id,
    *,
    stage_prefix="",
    verification_run=None,
    retrieval_query_index=0,
):
    """Retrieve once, preserving usable payloads if evidence persistence fails."""
    payload, raw_evidence_items = _retrieve_tavily(search_query)
    return _persist_tavily_retrieval(
        search_query,
        claim_id,
        payload,
        raw_evidence_items,
        stage_prefix=stage_prefix,
        verification_run=verification_run,
        retrieval_query_index=retrieval_query_index,
    )


def _merge_tavily_payloads(payloads):
    if not payloads:
        return {}
    if len(payloads) == 1:
        return payloads[0]

    base_payload = next(
        (payload for payload in payloads if isinstance(payload, dict) and payload),
        {},
    )
    merged_payload = dict(base_payload)
    merged_results = []
    seen_results = set()

    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        results = payload.get("results", [])
        if not isinstance(results, list):
            continue

        for result in results:
            if not isinstance(result, dict):
                continue

            raw_url = result.get("url")
            normalized_url = raw_url.strip() if isinstance(raw_url, str) else ""
            if normalized_url:
                identity = ("url", normalized_url.casefold())
            else:
                raw_title = result.get("title")
                raw_content = result.get("content")
                normalized_title = (
                    " ".join(raw_title.split()) if isinstance(raw_title, str) else ""
                )
                normalized_content = (
                    " ".join(raw_content.split())
                    if isinstance(raw_content, str)
                    else ""
                )
                identity = None
                if normalized_title or normalized_content:
                    identity = (
                        "content",
                        normalized_title.casefold(),
                        normalized_content.casefold(),
                    )

            if identity is not None and identity in seen_results:
                continue

            if identity is not None:
                seen_results.add(identity)
            merged_results.append(dict(result))

    merged_payload["results"] = merged_results
    return merged_payload


def _retrieve_and_ingest_tavily_queries(
    search_queries,
    claim_id,
    *,
    stage_prefix="",
    verification_run=None,
):
    bounded_queries = search_queries[:3]
    if not bounded_queries:
        return {}

    primary_query = bounded_queries[0]
    primary_bridge_kwargs = {"verification_run": verification_run}
    if stage_prefix:
        primary_bridge_kwargs["stage_prefix"] = stage_prefix
    primary_payload = _retrieve_and_ingest_tavily(
        primary_query,
        claim_id,
        **primary_bridge_kwargs,
    )
    payloads = [primary_payload]
    alternate_queries = list(enumerate(bounded_queries[1:], start=1))
    if not alternate_queries:
        return _merge_tavily_payloads(payloads)

    query_count = len(bounded_queries)
    retrieval_outcomes = {}
    query_started_at = {}

    if len(alternate_queries) == 1:
        query_index, search_query = alternate_queries[0]
        query_started_at[query_index] = time.perf_counter()
        try:
            retrieval_outcomes[query_index] = (True, _retrieve_tavily(search_query))
        except Exception as exc:
            retrieval_outcomes[query_index] = (False, exc)
    else:
        with ThreadPoolExecutor(max_workers=2) as executor:
            retrieval_futures = {}
            for query_index, search_query in alternate_queries:
                query_started_at[query_index] = time.perf_counter()
                retrieval_futures[query_index] = executor.submit(
                    _retrieve_tavily,
                    search_query,
                )

            for query_index, _search_query in alternate_queries:
                try:
                    retrieval_outcomes[query_index] = (
                        True,
                        retrieval_futures[query_index].result(),
                    )
                except Exception as exc:
                    retrieval_outcomes[query_index] = (False, exc)

    for query_index, search_query in alternate_queries:
        retrieval_succeeded, retrieval_result = retrieval_outcomes[query_index]
        if retrieval_succeeded:
            payload, raw_evidence_items = retrieval_result
            try:
                payload = _persist_tavily_retrieval(
                    search_query,
                    claim_id,
                    payload,
                    raw_evidence_items,
                    stage_prefix=stage_prefix,
                    verification_run=verification_run,
                    retrieval_query_index=query_index,
                )
            except Exception as exc:
                retrieval_succeeded = False
                retrieval_result = exc

        if not retrieval_succeeded:
            exc = retrieval_result

            error_label = type(exc).__name__
            logged_query_index = query_index + 1
            _log_stage(
                claim_id,
                f"{stage_prefix}tavily_alternate_query_failed",
                query_started_at[query_index],
                query_index=logged_query_index,
                query_count=query_count,
                error=error_label,
            )
            logger.warning(
                "Tavily alternate query failed for claim %s "
                "(query_index=%s, query_count=%s, error=%s).",
                claim_id,
                logged_query_index,
                query_count,
                error_label,
            )
            continue

        payloads.append(payload)

    return _merge_tavily_payloads(payloads)


PRIMARY_SOURCE_RECOVERY_RESULT_LIMIT = 3
# Primary-source recovery is optional and can repeat retrieval, assessment, and
# final reasoning. Once a verification is already near the manuscript's
# 90-second NFR ceiling, preserve the valid UNVERIFIED result instead of
# starting another potentially expensive provider cycle.
OPTIONAL_PRIMARY_SOURCE_RECOVERY_CUTOFF_SECONDS = 75.0


def _has_material_support_or_refutation(evidence_groups):
    return any(
        item.stance in {
            VerificationEvidence.Stance.SUPPORTS,
            VerificationEvidence.Stance.REFUTES,
        }
        for group in evidence_groups or ()
        for item in getattr(group, "evidence", ())
    )


def _attempt_primary_source_recovery(
    *,
    initial_result,
    cleaned_claim,
    claim_id,
    run,
    article_stance,
    official_rating_policy,
    gfc_evidence_assessed,
    is_text_claim,
    enforce_decisive_support=False,
    normal_tavily_had_results=False,
    noneditable_context_fallback=False,
    required_anchor_tokens=(),
    assertion_complete=True,
    pipeline_started_at=None,
    stage_prefix="",
):
    """Run at most one bounded open-domain recovery for true evidence gaps.

    Recovery is optional: provider failure preserves the already valid UNVERIFIED
    result. It never runs for conflicting/material evidence and never bypasses
    persisted assessment or the existing bounded final-evidence renderer.
    """
    if (
        run is None
        or not isinstance(initial_result, dict)
        or initial_result.get("verdict") != "UNVERIFIED"
        or not isinstance(cleaned_claim, str)
        or not cleaned_claim.strip()
    ):
        return initial_result

    if (
        isinstance(pipeline_started_at, Number)
        and not isinstance(pipeline_started_at, bool)
    ):
        elapsed_seconds = max(
            0.0,
            time.perf_counter() - float(pipeline_started_at),
        )
        if elapsed_seconds >= OPTIONAL_PRIMARY_SOURCE_RECOVERY_CUTOFF_SECONDS:
            _log_stage(
                claim_id,
                f"{stage_prefix}primary_source_recovery",
                time.perf_counter(),
                outcome="skipped_tail_latency_budget",
            )
            logger.info(
                "Skipping optional primary-source recovery for claim %s after "
                "%.2fs of pipeline runtime.",
                claim_id,
                elapsed_seconds,
            )
            return initial_result

    evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
    # Fail closed before any role filtering. Placeholder/malformed dossier values
    # must never reach the recovery path or trigger a second provider request.
    if evidence_dossier and any(
        not hasattr(group, "evidence") for group in evidence_dossier
    ):
        return initial_result

    secondary_groups = filter_reasoning_evidence_dossier_by_role(
        evidence_dossier,
        VerificationEvidence.EvidenceRole.SECONDARY,
    )
    # If normal Tavily returned results but none reached the persisted secondary
    # dossier, the problem is storage/linking rather than evidence scarcity.
    # Recovery must not hide that technical gap with a second search.
    if normal_tavily_had_results and not secondary_groups:
        _log_stage(
            claim_id,
            f"{stage_prefix}primary_source_recovery",
            time.perf_counter(),
            outcome="skipped_normal_evidence_persistence_unavailable",
        )
        return initial_result

    evaluation_groups = filter_reasoning_evidence_dossier_by_roles(
        evidence_dossier,
        (
            VerificationEvidence.EvidenceRole.FACT_CHECK,
            VerificationEvidence.EvidenceRole.SECONDARY,
        ),
    )
    if _has_material_support_or_refutation(evaluation_groups):
        return initial_result

    recovery_started_at = time.perf_counter()
    recovery_query = " ".join(cleaned_claim.split())[:300]
    try:
        provider = TavilyProvider(timeout=DEFAULT_HTTP_TIMEOUT_SEC)
        payload, raw_evidence_items = provider.search_with_payload(
            recovery_query,
            limit=PRIMARY_SOURCE_RECOVERY_RESULT_LIMIT,
            primary_source_recovery=True,
        )
    except Exception as exc:
        _log_stage(
            claim_id,
            f"{stage_prefix}primary_source_recovery_failed",
            recovery_started_at,
            error=type(exc).__name__,
        )
        logger.warning(
            "Optional primary-source recovery failed for claim %s: %s",
            claim_id,
            exc,
        )
        return initial_result

    if not raw_evidence_items:
        _log_stage(
            claim_id,
            f"{stage_prefix}primary_source_recovery",
            recovery_started_at,
            outcome="no_admitted_primary_sources",
            results=0,
        )
        return initial_result

    _persist_tavily_retrieval(
        recovery_query,
        claim_id,
        payload,
        raw_evidence_items,
        stage_prefix=f"{stage_prefix}recovery_",
        verification_run=run,
        retrieval_query_index=3,
    )

    evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
    if evidence_dossier and any(
        not hasattr(group, "evidence") for group in evidence_dossier
    ):
        return initial_result
    secondary_groups = filter_reasoning_evidence_dossier_by_role(
        evidence_dossier,
        VerificationEvidence.EvidenceRole.SECONDARY,
    )
    if secondary_groups:
        _assess_and_persist_reasoning_evidence(
            cleaned_claim,
            secondary_groups,
            claim_id,
            stage_prefix=f"{stage_prefix}recovery",
            material_scope_hardening=is_text_claim,
        )

    evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
    if evidence_dossier and any(
        not hasattr(group, "evidence") for group in evidence_dossier
    ):
        return initial_result
    evaluation_groups = filter_reasoning_evidence_dossier_by_roles(
        evidence_dossier,
        (
            VerificationEvidence.EvidenceRole.FACT_CHECK,
            VerificationEvidence.EvidenceRole.SECONDARY,
        ),
    )
    if not _has_material_support_or_refutation(evaluation_groups):
        _log_stage(
            claim_id,
            f"{stage_prefix}primary_source_recovery",
            recovery_started_at,
            outcome="no_material_evidence",
            results=len(raw_evidence_items),
        )
        return initial_result

    evidence_context = _render_bounded_persisted_evidence_context(
        evaluation_groups,
        cleaned_claim,
        article_stance,
    )
    if not evidence_context:
        return initial_result

    recovered = (
        _evaluate_persisted_with_official_rating_policy(
            cleaned_claim,
            evidence_context,
            article_stance,
            official_rating_policy,
            evidence_groups=evaluation_groups,
        )
        if gfc_evidence_assessed
        else evaluate_claim_with_persisted_evidence(
            cleaned_claim,
            evidence_context,
            article_stance,
            evidence_groups=evaluation_groups,
        )
    )
    recovered = calibrate_verdict_confidence(recovered, evaluation_groups)
    if (
        (is_text_claim or enforce_decisive_support)
        and not (
            gfc_evidence_assessed
            and official_rating_policy["resolution"]
            == OFFICIAL_FACT_CHECK_RESOLUTION_FAKE_CONFLICT
            and recovered.get("verdict") == "FAKE"
        )
    ):
        recovered = enforce_decisive_evidence_support(
            recovered,
            evaluation_groups,
            fail_on_completed_low_quality=True,
        )
    elif (
        (is_text_claim or enforce_decisive_support)
        and gfc_evidence_assessed
        and official_rating_policy["resolution"] == OFFICIAL_FACT_CHECK_RESOLUTION_FAKE_CONFLICT
        and recovered.get("verdict") == "FAKE"
    ):
        capture_guard(recovered, recovered, code="DECISIVE_SUPPORT",
                      status="SKIPPED_OFFICIAL_RATING")
    recovered = _apply_noneditable_fallback_verdict_policy(
        recovered,
        evaluation_groups,
        fallback_active=noneditable_context_fallback,
        required_anchor_tokens=required_anchor_tokens,
        assertion_complete=assertion_complete,
    )
    _log_stage(
        claim_id,
        f"{stage_prefix}primary_source_recovery",
        recovery_started_at,
        outcome="reevaluated",
        results=len(raw_evidence_items),
        verdict=recovered.get("verdict"),
    )
    return recovered


def _elapsed_ms(started_at):
    return int((time.perf_counter() - started_at) * 1000)


def _log_stage(claim_id, stage, started_at, **metadata):
    duration_ms = _elapsed_ms(started_at)
    details = " ".join(
        f"{key}={value}" for key, value in metadata.items() if value is not None
    )
    message = (
        f"PIPELINE_STAGE claim_id={claim_id} stage={stage} duration_ms={duration_ms}"
    )
    if details:
        message = f"{message} {details}"
    logger.info(message)
    record_pipeline_stage(stage, duration_ms, **metadata)


def _assess_and_persist_reasoning_evidence(
    claim_text,
    evidence_groups,
    claim_id,
    *,
    stage_prefix,
    material_scope_hardening=False,
):
    stage_name = f"{stage_prefix}_evidence_assessment"
    eligible_items = []
    for evidence_group in evidence_groups:
        for evidence_item in evidence_group.evidence:
            if (
                evidence_item.stance != VerificationEvidence.Stance.UNKNOWN
                or evidence_item.relevance_score is not None
                or evidence_item.directness_score is not None
            ):
                continue
            eligible_items.append(evidence_item)

    if not eligible_items:
        return

    assessment_started_at = time.perf_counter()
    try:
        assessments = assess_reasoning_evidence_batch_against_claim(
            claim_text,
            eligible_items,
            enforce_material_scope=material_scope_hardening,
        )
    except Exception as exc:
        _log_stage(
            claim_id,
            f"{stage_prefix}_evidence_assessment_batch",
            assessment_started_at,
            eligible_items=len(eligible_items),
            outcome="assessment_failed",
            error=str(exc)[:120],
        )
        logger.error(
            "Evidence assessment failed for claim %s (batch): %s",
            claim_id,
            exc,
        )
        return

    _log_stage(
        claim_id,
        f"{stage_prefix}_evidence_assessment_batch",
        assessment_started_at,
        eligible_items=len(eligible_items),
    )

    persistence_started_at = time.perf_counter()
    try:
        persistence_outcomes = persist_evidence_assessments_batch(
            eligible_items,
            assessments,
        )
    except Exception as exc:
        for evidence_item in eligible_items:
            _log_stage(
                claim_id,
                stage_name,
                persistence_started_at,
                evidence_link_id=evidence_item.evidence_link_id,
                outcome="persistence_failed",
                error=str(exc)[:120],
            )
            logger.error(
                "Evidence assessment persistence failed for claim %s, " "link %s: %s",
                claim_id,
                evidence_item.evidence_link_id,
                exc,
            )
        return

    for evidence_item, outcome in zip(eligible_items, persistence_outcomes):
        if outcome.error is not None:
            _log_stage(
                claim_id,
                stage_name,
                persistence_started_at,
                evidence_link_id=evidence_item.evidence_link_id,
                outcome="persistence_failed",
                error=str(outcome.error)[:120],
            )
            logger.error(
                "Evidence assessment persistence failed for claim %s, " "link %s: %s",
                claim_id,
                evidence_item.evidence_link_id,
                outcome.error,
            )
            continue
        _log_stage(
            claim_id,
            stage_name,
            persistence_started_at,
            evidence_link_id=evidence_item.evidence_link_id,
            persisted=outcome.persisted,
        )


SATIRE_PROVENANCE_EXTRACT_LIMIT = 2
SATIRE_PROVENANCE_EXTRACT_TIMEOUT_SEC = 8.0
SATIRE_PROVENANCE_EXTRACT_QUALITY_FLOOR = 0.50


def _has_satire_text_signal(value):
    if not isinstance(value, str):
        return False
    normalized = value.casefold()
    return "satir" in normalized or "parody" in normalized


def _satire_provenance_extract_urls(evidence_groups):
    """Select high-quality satire-title results whose snippet lacks provenance."""
    urls = []
    seen = set()
    for group in evidence_groups or ():
        for item in getattr(group, "evidence", ()):
            if getattr(item, "provider", None) != TAVILY_PROVIDER_NAME:
                continue
            url = getattr(item, "url", None)
            if not isinstance(url, str) or not url.strip():
                continue
            title = str(getattr(item, "title", "") or "")
            content = str(getattr(item, "content", "") or "")
            if not _has_satire_text_signal(title) or _has_satire_text_signal(content):
                continue
            relevance = getattr(item, "relevance_score", None)
            directness = getattr(item, "directness_score", None)
            try:
                quality = min(float(relevance), float(directness))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(quality) or quality < SATIRE_PROVENANCE_EXTRACT_QUALITY_FLOOR:
                continue
            normalized_url = url.strip()
            if normalized_url in seen:
                continue
            seen.add(normalized_url)
            urls.append(normalized_url)
            if len(urls) >= SATIRE_PROVENANCE_EXTRACT_LIMIT:
                return urls
    return urls


def _attempt_satire_provenance_enrichment(
    *,
    cleaned_claim,
    claim_id,
    run,
    secondary_groups,
    is_text_claim,
):
    """Fetch body text only for assessed results with a missing satire explanation.

    The original search result remains persisted. Extracted page text uses a
    separate provider identity so immutable evidence rows are never overwritten;
    canonical-source grouping still prevents the same webpage from becoming an
    independent source identity.
    """
    if run is None:
        return False
    urls = _satire_provenance_extract_urls(secondary_groups)
    if not urls:
        return False

    started_at = time.perf_counter()
    try:
        provider = TavilyProvider(timeout=SATIRE_PROVENANCE_EXTRACT_TIMEOUT_SEC)
        payload, raw_evidence_items = provider.extract_with_payload(
            urls,
            query=cleaned_claim,
            limit=SATIRE_PROVENANCE_EXTRACT_LIMIT,
            timeout=SATIRE_PROVENANCE_EXTRACT_TIMEOUT_SEC,
        )
    except Exception as exc:
        _log_stage(
            claim_id,
            "satire_provenance_extract",
            started_at,
            outcome="extract_failed",
            error=type(exc).__name__,
        )
        logger.warning(
            "Optional satire provenance extraction failed for claim %s: %s",
            claim_id,
            exc,
        )
        return False

    if not raw_evidence_items:
        _log_stage(
            claim_id,
            "satire_provenance_extract",
            started_at,
            outcome="no_extracted_content",
            results=0,
        )
        return False

    try:
        evidence_sources = ingest_raw_evidence(raw_evidence_items)
        links = link_evidence_sources_to_run(
            run,
            evidence_sources,
            evidence_role=VerificationEvidence.EvidenceRole.SECONDARY,
        )
        record_retrieval_provenance(
            links,
            provider=TAVILY_EXTRACT_PROVIDER_NAME,
            query=cleaned_claim,
            query_index=4,
        )
    except Exception as exc:
        _log_stage(
            claim_id,
            "satire_provenance_extract",
            started_at,
            outcome="persistence_failed",
            error=type(exc).__name__,
        )
        logger.warning(
            "Optional satire provenance extraction could not be persisted for "
            "claim %s: %s",
            claim_id,
            exc,
        )
        return False

    evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
    secondary_groups = filter_reasoning_evidence_dossier_by_role(
        evidence_dossier,
        VerificationEvidence.EvidenceRole.SECONDARY,
    )
    _assess_and_persist_reasoning_evidence(
        cleaned_claim,
        secondary_groups,
        claim_id,
        stage_prefix="satire_provenance_extract",
        material_scope_hardening=is_text_claim,
    )
    _log_stage(
        claim_id,
        "satire_provenance_extract",
        started_at,
        outcome="enriched",
        results=len(raw_evidence_items),
    )
    return True


# IMAGE PIPELINE
@shared_task
@verification_telemetry_scope()
@confidence_capture_scope()
def snippet_fact_check_process(
    image_hash,
    claim_id,
    check_deepfake=False,
    base64_string=None,
    triggered_by_id=None,
    verification_run_id=None,
):
    task_started_at = time.perf_counter()
    outcome = "completed"

    try:
        claim = Claim.objects.get(id=claim_id)
    except Claim.DoesNotExist:
        outcome = "claim_missing"
        logger.warning("Claim %s not found.", claim_id)
        _log_stage(claim_id, "snippet_task_total", task_started_at, outcome=outcome)
        return

    run = _load_or_start_verification_run(
        claim_id,
        triggered_by_id=triggered_by_id,
        verification_run_id=verification_run_id,
    )
    if run is not None and run.status == VerificationRun.Status.CANCELLED:
        return
    if not _verification_checkpoint(
        run,
        VerificationRun.ProgressStage.UNDERSTANDING_CLAIM,
    ):
        return

    media_fetch_started_at = time.perf_counter()
    image_bytes = None
    if base64_string:
        try:
            image_bytes = base64.b64decode(base64_string)
            _log_stage(
                claim_id,
                "fetch_media",
                media_fetch_started_at,
                status_code=200,
                bytes=len(image_bytes),
                source="base64_payload",
            )
        except Exception as exc:
            logger.error("Failed to decode provided base64 string: %s", exc)

    if not image_bytes:
        try:
            logger.info("Downloading image from Supabase: %s", claim.media_url)
            response = requests.get(
                claim.media_url, timeout=SUPABASE_MEDIA_FETCH_TIMEOUT_SEC
            )
            response.raise_for_status()
            image_bytes = response.content
            _log_stage(
                claim_id,
                "fetch_media",
                media_fetch_started_at,
                status_code=response.status_code,
                bytes=len(image_bytes),
            )
        except requests.RequestException as exc:
            outcome = "media_fetch_failed"
            logger.error("Media download failed for claim %s: %s", claim_id, exc)
            if not _verification_checkpoint(run):
                return
            _save_claim(
                claim_id,
                capture_origin({
                    "verdict": "UNVERIFIED",
                    "summary": "Could not retrieve the submitted image for analysis.",
                    "confidence_score": 0,
                }, "FALLBACK_ZERO", "MEDIA_RETRIEVAL_FAILED"),
                "System Error",
                "Image retrieval failed",
                "",
            )
            _log_stage(
                claim_id,
                "fetch_media_failed",
                media_fetch_started_at,
                error=str(exc)[:120],
            )
            _log_stage(claim_id, "snippet_task_total", task_started_at, outcome=outcome)
            if run is not None and not _finalize_requested_cancellation(run):
                abstain_verification_run(run)
            return

    if not _verification_checkpoint(run):
        return

    is_deepfake = False
    ai_prob = 0.0

    # 1. PARALLEL CHECK: Deepfake Detection
    if check_deepfake:
        deepfake_started_at = time.perf_counter()
        deepfake_result = detect_ai_image(image_bytes)
        ai_prob = deepfake_result.get("score", 0.0) if deepfake_result else 0.0
        fake_category = (
            deepfake_result.get("category", "Unknown") if deepfake_result else "Unknown"
        )
        _log_stage(
            claim_id,
            "deepfake_detection",
            deepfake_started_at,
            ai_probability=round(ai_prob, 4),
        )

        if ai_prob > 0.65:
            logger.info(
                "Deepfake detected for claim %s with confidence %.4f", claim_id, ai_prob
            )
            is_deepfake = True
            Claim.objects.filter(id=claim_id).update(is_ai_generated=True)
    else:
        logger.info("Skipping AI deepfake check based on user preference.")

    if not _verification_checkpoint(run):
        return

    # 2. PARALLEL CHECK: OCR
    ocr_started_at = time.perf_counter()
    try:
        ocr_result = extract_text_from_image(image_bytes)
    except OCRProviderUnavailableError:
        outcome = "ocr_unavailable"
        logger.warning("OCR unavailable for claim %s.", claim_id)
        _log_stage(claim_id, "ocr_failed", ocr_started_at, outcome=outcome)
        _log_stage(claim_id, "snippet_task_total", task_started_at, outcome=outcome)
        if run is not None and not _finalize_requested_cancellation(run):
            fail_verification_run(
                run,
                failure_stage="ocr",
                failure_code="OCR_UNAVAILABLE",
                failure_message="OCR provider was unavailable.",
            )
        return
    _log_stage(claim_id, "ocr", ocr_started_at, text_length=len(ocr_result or ""))

    if not _verification_checkpoint(run):
        return

    if not ocr_result:
        # If there is no text, BUT it is an AI image, give them a verdict!
        if is_deepfake:
            _set_claimability_status(
                claim_id,
                Claim.ClaimabilityStatus.CLAIMABLE,
            )
            ai_verdict = {
                "verdict": "MISLEADING",
                "summary": f"This image contains no verifiable text, but forensic analysis indicates with {int(ai_prob * 100)}% confidence that the image itself is AI-generated ({fake_category}).",
                "confidence_score": int(ai_prob * 100),
            }
            if not _verification_checkpoint(
                run,
                VerificationRun.ProgressStage.FINALIZING_RESULT,
            ):
                return
            capture_origin(ai_verdict, "FORENSIC_MODEL", "IMAGE_FORENSIC_MODEL",
                           scope="IMAGE_FORENSIC")
            _save_claim(
                claim_id, ai_verdict, "AI Deepfake Detector", "AI Generated Image"
            )
            if run is not None and not _finalize_requested_cancellation(run):
                complete_verification_run(run)
            outcome = "no_text_deepfake_verdict"
        else:
            # No text and not a deepfake = delete it unless the user cancelled.
            if not _verification_checkpoint(run):
                outcome = "cancelled"
                return
            discard_current_verification_telemetry()
            Claim.objects.filter(id=claim_id).delete()
            outcome = "no_text_deleted"

        _log_stage(claim_id, "ocr_no_text", ocr_started_at, outcome=outcome)
        _log_stage(claim_id, "snippet_task_total", task_started_at, outcome=outcome)
        return

    logger.info("Image processed successfully. Passing to Core Text Pipeline...")
    # 3. Hand off the text to the fact-checker!
    core_pipeline_started_at = time.perf_counter()
    execute_core_text_pipeline(
        ocr_result,
        claim_id,
        triggered_by_id=triggered_by_id,
        verification_run_id=(str(run.pk) if run is not None else None),
    )
    _log_stage(claim_id, "execute_core_text_pipeline", core_pipeline_started_at)
    _log_stage(claim_id, "snippet_task_total", task_started_at, outcome=outcome)


@shared_task
@verification_telemetry_scope()
@llm_provider_scope()
def classify_investigation_claim_task(claim_id):
    """Run one classification job with the same provider job scope as verification."""
    from .investigation_classifier import classify_investigation_claim
    return classify_investigation_claim(claim_id)


# TEXT PIPELINE
@shared_task
@verification_telemetry_scope()
def text_fact_check_process(
    raw_text,
    claim_id,
    triggered_by_id=None,
    verification_run_id=None,
):
    task_started_at = time.perf_counter()
    logger.info("Received raw text. Passing to Core Text Pipeline...")

    execute_core_text_pipeline(
        raw_text,
        claim_id,
        triggered_by_id=triggered_by_id,
        verification_run_id=verification_run_id,
    )
    _log_stage(
        claim_id, "text_task_total", task_started_at, text_length=len(raw_text or "")
    )


def _resolve_triggered_by(triggered_by_id):
    if triggered_by_id is None:
        return None
    return User.objects.filter(pk=triggered_by_id).first()


def _load_or_start_verification_run(
    claim_id,
    *,
    triggered_by_id=None,
    verification_run_id=None,
):
    run_claim = Claim.objects.filter(id=claim_id).first()
    if run_claim is None:
        return None

    if verification_run_id is None:
        run = create_verification_run(
            run_claim,
            triggered_by=_resolve_triggered_by(triggered_by_id),
        )
        run = start_verification_run(run)
        bind_verification_run(run)
        return run

    run = VerificationRun.objects.filter(
        pk=verification_run_id,
        claim_id=claim_id,
    ).first()
    if run is None:
        raise ValueError("Verification run does not belong to the queued claim.")

    if run.status == VerificationRun.Status.CANCELLED:
        return run

    if run.status == VerificationRun.Status.PENDING:
        try:
            run = start_verification_run(run)
        except InvalidVerificationRunTransition:
            run.refresh_from_db()
            if run.status == VerificationRun.Status.CANCELLED:
                return run
            raise
    elif run.status != VerificationRun.Status.RUNNING:
        return run

    bind_verification_run(run)
    return run


def _verification_checkpoint(run, progress_stage=None):
    if run is None:
        return True

    current = VerificationRun.objects.filter(pk=run.pk).only(
        "status",
        "cancel_requested_at",
        "progress_stage",
    ).first()
    if current is None:
        return False

    if current.status == VerificationRun.Status.CANCELLED:
        return False
    if current.status not in {
        VerificationRun.Status.PENDING,
        VerificationRun.Status.RUNNING,
    }:
        return False

    if current.cancel_requested_at is not None:
        if current.status in {
            VerificationRun.Status.PENDING,
            VerificationRun.Status.RUNNING,
        }:
            try:
                cancel_verification_run(current)
            except InvalidVerificationRunTransition:
                pass
        return False

    if progress_stage is not None:
        current = update_verification_progress(current, progress_stage)
        if current.cancel_requested_at is not None:
            try:
                cancel_verification_run(current)
            except InvalidVerificationRunTransition:
                pass
            return False

    return True


def _finalize_requested_cancellation(run):
    if run is None or not verification_cancellation_requested(run):
        return False

    current = VerificationRun.objects.filter(pk=run.pk).first()
    if current is None or current.status == VerificationRun.Status.CANCELLED:
        return True
    if current.status in {
        VerificationRun.Status.PENDING,
        VerificationRun.Status.RUNNING,
    }:
        try:
            cancel_verification_run(current)
        except InvalidVerificationRunTransition:
            pass
        return True
    return False


@verification_telemetry_scope()
@llm_provider_scope()
@confidence_capture_scope()
def execute_core_text_pipeline(
    raw_text,
    claim_id,
    triggered_by_id=None,
    verification_run_id=None,
):
    """The shared brain for both Snippets and pure Text claims."""

    # --- 1. SECOND CHANCE TEXT DEDUPLICATION ---

    pipeline_started_at = time.perf_counter()

    # API-created runs let the extension cancel even before Celery starts.
    # Direct task/test invocation still falls back to creating a run here.
    run_claim = Claim.objects.filter(id=claim_id).first()
    run = _load_or_start_verification_run(
        claim_id,
        triggered_by_id=triggered_by_id,
        verification_run_id=verification_run_id,
    )
    if run is not None and run.status == VerificationRun.Status.CANCELLED:
        return
    if not _verification_checkpoint(
        run,
        VerificationRun.ProgressStage.UNDERSTANDING_CLAIM,
    ):
        return

    selected_verdict = None
    published_resolution = False
    noneditable_context_fallback = False
    noneditable_fallback_anchor_tokens = ()
    noneditable_fallback_assertion_complete = True
    pipeline_error = None
    runtime_error_propagating = False
    try:
        from .claim_matching import compute_fingerprint, find_matching_claim

        text_fingerprint = compute_fingerprint("TEXT", raw_text)
        matched_claim = find_matching_claim(
            text_fingerprint,
            "TEXT",
            context_text=raw_text,
            allow_semantic_fallback=False,
        )

        # A matching claim is not proof of a reusable factual conclusion.
        # Pending, UNVERIFIED, OUT_OF_SCOPE, and unrecognized AI verdicts
        # must not short-circuit this run. A previous unresolved result
        # cannot replace fresh evidence retrieval or a fresh ClaimGate.
        # The explicit current-input OUT_OF_SCOPE gate stays authoritative.
        reusable_ai_verdicts = {
            "FACT", "FAKE", "MISLEADING", "SATIRE",
        }
        has_second_chance_match = (
            matched_claim is not None
            and str(matched_claim.id) != str(claim_id)
            and matched_claim.ai_verdict in reusable_ai_verdicts
            and has_current_completed_verification_run(matched_claim)
        )
        is_image_claim = (
            run_claim is not None and run_claim.claim_type == Claim.ClaimType.IMAGE
        )
        is_text_claim = (
            run_claim is not None and run_claim.claim_type == Claim.ClaimType.TEXT
        )

        # IMAGE claims get a deterministic exact-authority opportunity on
        # raw OCR text before any LLM ClaimGate rewriting. This preserves the
        # B.1A authority rule: AI may assist verification, but it must not be
        # required to restate a claim before deterministic identity can match.
        if is_image_claim:
            if not _verification_checkpoint(
                run,
                VerificationRun.ProgressStage.CHECKING_FACT_CHECKS,
            ):
                return
            if _resolve_exact_published_claim(run_claim, raw_text):
                published_resolution = True
                return

        # Automated cache reuse is intentionally deferred until the current
        # input has passed ClaimGate. Exact published IMAGE authority above is
        # deterministic proposition identity and remains a safe early exit.
        # -------------------------------------------

        outcome = "completed"

        try:
            clean_started_at = time.perf_counter()
            cleaned = clean_ocr_text(raw_text)
            _log_stage(
                claim_id,
                "clean_ocr_text",
                clean_started_at,
                text_length=len(raw_text or ""),
            )
            if not _verification_checkpoint(run):
                outcome = "cancelled"
                return

            cleaned_claim = cleaned.get("cleaned_claim")
            search_query = cleaned.get("search_query")
            search_queries = _claim_gate_retrieval_queries(cleaned)
            article_stance = cleaned.get("article_stance", "NEUTRAL")

            if cleaned_claim == "OUT_OF_SCOPE":
                logger.info("Claim %s was gated as out of scope.", claim_id)
                _set_claimability_status(
                    claim_id,
                    Claim.ClaimabilityStatus.OUT_OF_SCOPE,
                )
                outcome = "abstained_out_of_scope"
                selected_verdict = "OUT_OF_SCOPE"
                return

            if (
                cleaned_claim == "INSUFFICIENT_CONTEXT"
                and is_text_claim
                and can_rescue_direct_text_insufficient_context(raw_text)
            ):
                rescue_started_at = time.perf_counter()
                submitted_claim = " ".join(raw_text.split())
                cleaned_claim = submitted_claim
                search_query = submitted_claim
                search_queries = [submitted_claim]
                article_stance = "NEUTRAL"
                _log_stage(
                    claim_id,
                    "direct_text_context_rescue",
                    rescue_started_at,
                    outcome="claimable",
                    query_count=1,
                )

            if cleaned_claim == "INSUFFICIENT_CONTEXT":
                if not is_image_claim:
                    logger.info("Claim %s needs more context.", claim_id)
                    _set_claimability_status(
                        claim_id,
                        Claim.ClaimabilityStatus.INSUFFICIENT_CONTEXT,
                    )
                    outcome = "abstained_insufficient_context"
                    selected_verdict = "INSUFFICIENT_CONTEXT"
                    return

                fallback_started_at = time.perf_counter()
                fallback_result = extract_source_bounded_noneditable_claim(
                    raw_text,
                    source_kind="IMAGE",
                )
                noneditable_context_fallback = True
                noneditable_fallback_anchor_tokens = tuple(
                    fallback_result.get("_material_anchor_tokens") or ()
                )
                noneditable_fallback_assertion_complete = bool(
                    fallback_result.get("_assertion_complete")
                )
                cleaned_claim = fallback_result.get("cleaned_claim")
                search_query = fallback_result.get("search_query")
                search_queries = _claim_gate_retrieval_queries(fallback_result)
                article_stance = fallback_result.get(
                    "article_stance",
                    article_stance,
                )
                _log_stage(
                    claim_id,
                    "image_context_fallback",
                    fallback_started_at,
                    outcome=cleaned_claim,
                    query_count=len(search_queries),
                )

                if cleaned_claim == "OUT_OF_SCOPE":
                    logger.info(
                        "Claim %s was gated as out of scope by image fallback.",
                        claim_id,
                    )
                    _set_claimability_status(
                        claim_id,
                        Claim.ClaimabilityStatus.OUT_OF_SCOPE,
                    )
                    outcome = "abstained_out_of_scope"
                    selected_verdict = "OUT_OF_SCOPE"
                    return

                if (
                    cleaned_claim == "INSUFFICIENT_CONTEXT"
                    or not search_queries
                ):
                    _save_context_limited_unverified(
                        claim_id,
                        raw_text,
                        source_kind="IMAGE",
                    )
                    outcome = "context_fallback_unverified"
                    selected_verdict = "UNVERIFIED"
                    return

            if is_text_claim:
                fidelity_started_at = time.perf_counter()
                fidelity_result = inspect_direct_text_claim_fidelity(
                    raw_text,
                    cleaned_claim,
                    return_reason=True,
                )
                if (
                    isinstance(fidelity_result, tuple)
                    and len(fidelity_result) == 2
                ):
                    fidelity_outcome, fidelity_reason = fidelity_result
                else:
                    # Preserve compatibility with older test/integration seams
                    # that mock the historical PASS/FAIL/SKIP string contract.
                    fidelity_outcome = fidelity_result
                    fidelity_reason = "LEGACY_STATUS_ONLY"
                _log_stage(
                    claim_id,
                    "claim_fidelity_guard",
                    fidelity_started_at,
                    outcome=fidelity_outcome.lower(),
                    reason_code=fidelity_reason,
                )

                # Direct TEXT submissions are already the user's explicit
                # proposition. ClaimGate remains responsible for claimability and
                # retrieval-query generation, but its paraphrase must never become
                # a different truth target. This also turns a fidelity mismatch
                # into a safe recovery instead of rejecting a valid explicit claim.
                submitted_claim = " ".join(raw_text.split())
                if submitted_claim:
                    cleaned_claim = submitted_claim

                if fidelity_outcome == "FAIL" and submitted_claim:
                    # Put the source-bounded proposition first so a lossy or
                    # hallucinatory ClaimGate query cannot become the only
                    # retrieval route. Keep the remaining generated alternatives
                    # only as secondary retrieval aids.
                    source_query = submitted_claim[:200]
                    search_queries = [
                        source_query,
                        *[
                            query for query in search_queries
                            if query.casefold() != source_query.casefold()
                        ],
                    ][:3]
                    search_query = search_queries[0]

            _set_claimability_status(
                claim_id,
                Claim.ClaimabilityStatus.CLAIMABLE,
            )
            _persist_subject_classification_input(claim_id, cleaned_claim)
            target_claim = Claim.objects.filter(id=claim_id).first()

            if has_second_chance_match and not is_image_claim:
                selected_verdict = _reuse_second_chance_ai_analysis(
                    matched_claim,
                    claim_id,
                    schedule_classification=False,
                )
                return

            # TEXT and IMAGE claims share the same publication-authority rule:
            # semantic/full-text Vault similarity only discovers candidates. A
            # publication becomes authoritative only after exact canonical identity
            # or strict proposition-equivalence validation.
            if not _verification_checkpoint(
                run,
                VerificationRun.ProgressStage.CHECKING_FACT_CHECKS,
            ):
                outcome = "cancelled"
                return
            vault_started_at = None
            vault_match = None
            related_candidate = None
            if target_claim is not None and (is_image_claim or is_text_claim):
                if _resolve_exact_published_claim(
                    target_claim,
                    cleaned_claim,
                    schedule_classification=False,
                ):
                    published_resolution = True
                    return

                vault_started_at = time.perf_counter()
                vault_match = search_official_vault(
                    cleaned_claim,
                    target_claim=target_claim,
                )
                if vault_match:
                    logger.info("Vault match found for claim %s!", claim_id)
                    if _resolve_equivalent_published_claim(
                        target_claim,
                        cleaned_claim,
                        vault_match,
                        schedule_classification=False,
                    ):
                        published_resolution = True
                        return

                    if is_image_claim:
                        related_candidate = vault_match
                        # IMAGE may retain a non-authoritative Vault candidate
                        # for optional post-save related-context validation.
                        _log_stage(
                            claim_id,
                            "vault_related_validation_deferred",
                            time.perf_counter(),
                            outcome="awaiting_primary_result",
                        )
                    else:
                        # TEXT has no related-context binding. A merely similar
                        # publication must not influence or terminate the verdict.
                        _log_stage(
                            claim_id,
                            "vault_equivalence_rejected",
                            time.perf_counter(),
                            outcome="fresh_retrieval_required",
                        )
                    vault_match = None

                if (
                    is_image_claim
                    and has_second_chance_match
                    and not noneditable_context_fallback
                ):
                    selected_verdict = _reuse_second_chance_ai_analysis(
                        matched_claim,
                        claim_id,
                        schedule_classification=False,
                    )
                    # Cached result persistence is also a completed primary
                    # analysis. Schedule optional context only afterwards.
                    if related_candidate is not None:
                        target_claim.refresh_from_db(fields=["last_updated"])
                        _record_related_published_claim(
                            target_claim, cleaned_claim, related_candidate,
                        )
                    return

            if article_stance == "SATIRE":
                _save_claim(
                    claim_id,
                    capture_origin({
                        "verdict": "SATIRE",
                        "summary": (
                            "The submitted content comes from a configured satire or parody publication, "
                            "so its claims are presented as parody rather than factual reporting. "
                            "The SATIRE classification is based on the submitted source's known provenance, "
                            "not on whether individual exaggerated details resemble real events."
                        ),
                        "confidence_score": 99,
                    }, "RULE_ASSIGNED", "SATIRE_TEXT_IMAGE_SHORTCUT"),
                    "Satire Detection",
                    cleaned_claim,
                    [],
                    **(
                        {
                            "related_proposition": cleaned_claim,
                            "related_candidate": related_candidate,
                        } if is_image_claim else {}
                    ),
                )
                outcome = "satire_stance_shortcut"
                selected_verdict = "SATIRE"
                _log_stage(
                    claim_id,
                    "core_text_pipeline_total",
                    pipeline_started_at,
                    outcome=outcome,
                )
                return

            # Similar Vault candidates that were not proven equivalent never
            # become verdict evidence. Continue with fresh GFC/Tavily retrieval.

            # Try GFC first — return early only for proposition-covering decisive evidence
            if not _verification_checkpoint(
                run,
                VerificationRun.ProgressStage.CHECKING_FACT_CHECKS,
            ):
                outcome = "cancelled"
                return
            gfc_started_at = time.perf_counter()
            gfc_claims = []
            is_relevant = False
            gfc_terminally_sufficient = False
            gfc_coverage_reason_code = "NO_RELEVANT_CANDIDATE"
            gfc_evidence_assessed = False
            official_rating_policy = {
                "resolution": OFFICIAL_FACT_CHECK_RESOLUTION_NONE,
                "satire_evidence_ids": (),
                "misleading_evidence_ids": (),
                "false_evidence_ids": (),
            }
            precheck_fact_check_groups = ()

            try:
                gfc_data = _retrieve_and_ingest_gfc_queries(
                    search_queries,
                    claim_id,
                    verification_run=run,
                )
                if not _verification_checkpoint(run):
                    outcome = "cancelled"
                    return

                gfc_claims = gfc_data.get(
                    "claims",
                    [],
                )
                _log_stage(
                    claim_id,
                    "gfc_search",
                    gfc_started_at,
                    claims=len(gfc_claims),
                )

                rating_policy_logged = False
                if gfc_claims and run is not None:
                    evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
                    precheck_fact_check_groups = (
                        filter_reasoning_evidence_dossier_by_role(
                            evidence_dossier,
                            VerificationEvidence.EvidenceRole.FACT_CHECK,
                        )
                    )
                    if precheck_fact_check_groups:
                        official_rating_started_at = time.perf_counter()
                        official_rating_policy = (
                            _resolve_official_fact_check_rating_policy(
                                cleaned_claim,
                                precheck_fact_check_groups,
                            )
                        )
                        if _official_rating_policy_has_signal(
                            official_rating_policy
                        ):
                            _log_stage(
                                claim_id,
                                "gfc_official_rating_resolution",
                                official_rating_started_at,
                                resolution=official_rating_policy["resolution"],
                            )
                            rating_policy_logged = True

                if gfc_claims:
                    coverage_started_at = time.perf_counter()
                    reviewed_claims = [
                        claim_data.get("text", "")
                        for claim_data in gfc_claims[:5]
                        if isinstance(claim_data, dict)
                    ]
                    coverage = None
                    if not _official_rating_policy_has_signal(
                        official_rating_policy
                    ):
                        coverage = assess_fact_check_proposition_coverage(
                            cleaned_claim,
                            reviewed_claims,
                        )
                        if precheck_fact_check_groups:
                            official_rating_started_at = time.perf_counter()
                            official_rating_policy = (
                                _resolve_official_fact_check_rating_policy(
                                    cleaned_claim,
                                    precheck_fact_check_groups,
                                    coverage=coverage,
                                )
                            )
                            if not rating_policy_logged:
                                _log_stage(
                                    claim_id,
                                    "gfc_official_rating_resolution",
                                    official_rating_started_at,
                                    resolution=official_rating_policy["resolution"],
                                )
                                rating_policy_logged = True

                    if (
                        official_rating_policy["resolution"]
                        != OFFICIAL_FACT_CHECK_RESOLUTION_NONE
                    ):
                        is_relevant = True
                        gfc_terminally_sufficient = True
                        gfc_coverage_reason_code = "EXACT_OR_EQUIVALENT_COVERAGE"
                        coverage_candidate_count = (
                            coverage["candidate_count"]
                            if coverage is not None
                            else len(reviewed_claims)
                        )
                        coverage_relevant_count = (
                            coverage["relevant_candidate_count"]
                            if coverage is not None
                            else 1
                        )
                        coverage_covered_count = (
                            coverage["covered_candidate_count"]
                            if coverage is not None
                            else 1
                        )
                        _log_stage(
                            claim_id,
                            "gfc_relevance_bypassed",
                            time.perf_counter(),
                            outcome="official_rating_resolution",
                            resolution=official_rating_policy["resolution"],
                        )
                    elif official_rating_policy["misleading_evidence_ids"]:
                        # A proposition-covering structured Misleading rating is
                        # a claim-scoped context signal, not a final verdict.
                        # Continue to web enrichment and evidence-bound arbitration.
                        is_relevant = True
                        gfc_terminally_sufficient = False
                        gfc_coverage_reason_code = "EXACT_OR_EQUIVALENT_COVERAGE"
                        coverage_candidate_count = (
                            coverage["candidate_count"]
                            if coverage is not None
                            else len(reviewed_claims)
                        )
                        coverage_relevant_count = (
                            coverage["relevant_candidate_count"]
                            if coverage is not None
                            else 1
                        )
                        coverage_covered_count = (
                            coverage["covered_candidate_count"]
                            if coverage is not None
                            else 1
                        )
                        _log_stage(
                            claim_id,
                            "gfc_relevance_bypassed",
                            time.perf_counter(),
                            outcome="structured_misleading_signal",
                            resolution=official_rating_policy["resolution"],
                        )
                    else:
                        if coverage is None:
                            coverage = assess_fact_check_proposition_coverage(
                                cleaned_claim,
                                reviewed_claims,
                            )
                        is_relevant = coverage["relevant_candidate_count"] > 0
                        gfc_terminally_sufficient = coverage["terminally_sufficient"]
                        gfc_coverage_reason_code = coverage["reason_code"]
                        coverage_candidate_count = coverage["candidate_count"]
                        coverage_relevant_count = coverage[
                            "relevant_candidate_count"
                        ]
                        coverage_covered_count = coverage[
                            "covered_candidate_count"
                        ]
                    _log_stage(
                        claim_id,
                        "gfc_proposition_coverage_check",
                        coverage_started_at,
                        candidate_count=coverage_candidate_count,
                        relevant_candidate_count=coverage_relevant_count,
                        covered_candidate_count=coverage_covered_count,
                        terminally_sufficient=gfc_terminally_sufficient,
                        reason_code=gfc_coverage_reason_code,
                    )
            except Exception as e:
                _log_stage(
                    claim_id, "gfc_search_failed", gfc_started_at, error=str(e)[:120]
                )
                logger.error("GFC error for claim %s: %s", claim_id, e)

            requires_structured_misleading_enrichment = (
                _requires_structured_misleading_enrichment(
                    official_rating_policy,
                    gfc_terminally_sufficient=gfc_terminally_sufficient,
                )
            )

            if gfc_claims and is_relevant:
                gfc_eval_started_at = time.perf_counter()
                gfc_evaluation_deferred = bool(
                    run is not None
                    and (
                        requires_structured_misleading_enrichment
                        or not gfc_terminally_sufficient
                    )
                )
                if run is None:
                    ai_verdict = evaluate_image_claim_with_gfc(
                        cleaned_claim,
                        gfc_data,
                        article_stance,
                    )
                    ai_verdict = _apply_noneditable_fallback_verdict_policy(
                        ai_verdict,
                        (),
                        fallback_active=noneditable_context_fallback,
                        required_anchor_tokens=noneditable_fallback_anchor_tokens,
                        assertion_complete=noneditable_fallback_assertion_complete,
                    )
                    has_persisted_evidence = True
                else:
                    fact_check_groups = precheck_fact_check_groups
                    if not fact_check_groups:
                        evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
                        fact_check_groups = filter_reasoning_evidence_dossier_by_role(
                            evidence_dossier,
                            VerificationEvidence.EvidenceRole.FACT_CHECK,
                        )
                    if fact_check_groups and not gfc_evaluation_deferred:
                        if not _verification_checkpoint(
                            run,
                            VerificationRun.ProgressStage.REVIEWING_EVIDENCE,
                        ):
                            outcome = "cancelled"
                            return
                        _assess_and_persist_reasoning_evidence(
                            cleaned_claim,
                            fact_check_groups,
                            claim_id,
                            stage_prefix="gfc",
                            **(
                                {"material_scope_hardening": True}
                                if is_text_claim
                                else {}
                            ),
                        )
                        if not _verification_checkpoint(run):
                            outcome = "cancelled"
                            return
                        gfc_evidence_assessed = True
                        evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
                        fact_check_groups = filter_reasoning_evidence_dossier_by_role(
                            evidence_dossier,
                            VerificationEvidence.EvidenceRole.FACT_CHECK,
                        )
                    evidence_context = _render_bounded_persisted_evidence_context(
                        fact_check_groups, cleaned_claim, article_stance
                    )
                    has_persisted_evidence = bool(evidence_context)
                    if gfc_evaluation_deferred:
                        _log_stage(
                            claim_id,
                            "gfc_final_evaluation_skipped",
                            gfc_eval_started_at,
                            reason=(
                                "structured_misleading_requires_enrichment"
                                if requires_structured_misleading_enrichment
                                else "nonterminal_gfc_requires_enrichment"
                            ),
                            terminally_sufficient=gfc_terminally_sufficient,
                        )
                    elif has_persisted_evidence:
                        if not _verification_checkpoint(
                            run,
                            VerificationRun.ProgressStage.FINALIZING_RESULT,
                        ):
                            outcome = "cancelled"
                            return
                        try:
                            ai_verdict = _evaluate_persisted_with_official_rating_policy(
                                cleaned_claim,
                                evidence_context,
                                article_stance,
                                official_rating_policy,
                                evidence_groups=fact_check_groups,
                            )
                            ai_verdict = calibrate_verdict_confidence(
                                ai_verdict,
                                fact_check_groups,
                            )
                            if (
                                is_text_claim
                                and not (
                                    official_rating_policy["resolution"]
                                    == OFFICIAL_FACT_CHECK_RESOLUTION_FAKE_CONFLICT
                                    and ai_verdict.get("verdict") == "FAKE"
                                )
                            ):
                                ai_verdict = enforce_decisive_evidence_support(
                                    ai_verdict,
                                    fact_check_groups,
                                )
                            elif (
                                is_text_claim
                                and official_rating_policy["resolution"] == OFFICIAL_FACT_CHECK_RESOLUTION_FAKE_CONFLICT
                                and ai_verdict.get("verdict") == "FAKE"
                            ):
                                capture_guard(ai_verdict, ai_verdict, code="DECISIVE_SUPPORT",
                                              status="SKIPPED_OFFICIAL_RATING")
                            ai_verdict = _apply_noneditable_fallback_verdict_policy(
                                ai_verdict,
                                fact_check_groups,
                                fallback_active=noneditable_context_fallback,
                                required_anchor_tokens=noneditable_fallback_anchor_tokens,
                                assertion_complete=noneditable_fallback_assertion_complete,
                            )
                        except LLMProviderUnavailableError:
                            raise
                        except Exception as exc:
                            has_persisted_evidence = False
                            _log_stage(
                                claim_id,
                                "gfc_llm_evaluation_failed",
                                gfc_eval_started_at,
                                error=str(exc)[:120],
                            )
                            logger.error(
                                "GFC persisted-evidence evaluation failed "
                                "for claim %s: %s",
                                claim_id,
                                exc,
                            )
                    else:
                        _log_stage(
                            claim_id,
                            "gfc_persisted_evidence_unavailable",
                            gfc_eval_started_at,
                            verification_run_id=run.pk,
                        )

                if gfc_evaluation_deferred:
                    _log_stage(
                        claim_id,
                        "gfc_continued_to_tavily",
                        gfc_eval_started_at,
                        gfc_verdict=None,
                        terminally_sufficient=gfc_terminally_sufficient,
                        reason_code=gfc_coverage_reason_code,
                        evaluation=(
                            "deferred_for_structured_misleading_enrichment"
                            if requires_structured_misleading_enrichment
                            else "deferred_for_nonterminal_gfc_enrichment"
                        ),
                    )
                elif has_persisted_evidence:
                    _log_stage(
                        claim_id,
                        "gfc_llm_evaluation",
                        gfc_eval_started_at,
                        verdict=ai_verdict.get("verdict"),
                    )
                    gfc_candidate_verdict = (
                        ai_verdict.get("verdict")
                        if isinstance(ai_verdict, dict)
                        else None
                    )
                    if (
                        gfc_terminally_sufficient
                        and gfc_candidate_verdict
                        in {"FACT", "FAKE", "MISLEADING", "SATIRE"}
                    ):
                        source_urls = []
                        for claim_data in gfc_claims[:3]:
                            review_url = claim_data.get("claimReview", [{}])[0].get(
                                "url", ""
                            )
                            if review_url:
                                source_urls.append(review_url)

                        # Report cards project the persisted FACT_CHECK evidence
                        # that actually reached the terminal GFC evaluator.
                        report_sources = (
                            persisted_evidence_source_previews(
                                run, VerificationEvidence.EvidenceRole.FACT_CHECK,
                            ) if run is not None else source_urls
                        )
                        save_started_at = time.perf_counter()
                        _save_claim(
                            claim_id,
                            ai_verdict,
                            "Official Fact Check",
                            cleaned_claim,
                            report_sources,
                            **(
                                {
                                    "related_proposition": cleaned_claim,
                                    "related_candidate": related_candidate,
                                }
                                if is_image_claim else {}
                            ),
                        )
                        _log_stage(
                            claim_id,
                            "save_claim",
                            save_started_at,
                            source_type="Official Fact Check",
                        )
                        outcome = "completed_gfc"
                        selected_verdict = gfc_candidate_verdict
                        return

                    _log_stage(
                        claim_id,
                        "gfc_continued_to_tavily",
                        gfc_eval_started_at,
                        gfc_verdict=gfc_candidate_verdict,
                        terminally_sufficient=gfc_terminally_sufficient,
                        reason_code=gfc_coverage_reason_code,
                    )

            # Fallback — Tavily web search
            if not _verification_checkpoint(
                run,
                VerificationRun.ProgressStage.SEARCHING_SOURCES,
            ):
                outcome = "cancelled"
                return
            tavily_started_at = time.perf_counter()
            try:
                tavily_response = _retrieve_and_ingest_tavily_queries(
                    search_queries,
                    claim_id,
                    verification_run=run,
                )
                if not _verification_checkpoint(run):
                    outcome = "cancelled"
                    return
            except Exception as e:
                _log_stage(
                    claim_id,
                    "tavily_search_failed",
                    tavily_started_at,
                    error=str(e)[:120],
                )
                logger.error("Tavily error for claim %s: %s", claim_id, e)
                raise EvidenceRetrievalUnavailableError(
                    "Required Tavily evidence retrieval failed."
                ) from e
            else:
                tavily_results = tavily_response.get("results", [])
                _log_stage(
                    claim_id,
                    "tavily_search",
                    tavily_started_at,
                    results=len(tavily_results),
                )

                source_urls = [
                    {
                        "url": result.get("url"),
                        "title": result.get("title", "External Source"),
                        "snippet": result.get("content", "")[:250] + "...",
                    }
                    for result in tavily_results[:3]
                    if result.get("url")
                ]

                tavily_eval_started_at = time.perf_counter()
                evaluator_invoked = False
                if run is None:
                    tavily_answer = tavily_response.get(
                        "answer", "No additional web context found."
                    )
                    results_context = ""
                    for index, result in enumerate(tavily_results[:3]):
                        results_context += (
                            f"Source {index + 1}: "
                            f"{result.get('title', 'No Title')}\n"
                            f"URL: {result.get('url', '')}\n"
                            f"Content: {result.get('content', '')}\n\n"
                        )
                    combined_context = (
                        "Text Extracted From Image "
                        "(Do NOT use this as evidence to prove itself):\n"
                        f"{raw_text}\n\nWeb Search Answer:\n{tavily_answer}\n\n"
                        f"Top Search Results:\n{results_context}"
                    )
                    evaluator_invoked = True
                    ai_verdict = evaluate_image_claim_with_tavily(
                        cleaned_claim,
                        combined_context,
                        article_stance,
                    )
                    ai_verdict = _apply_noneditable_fallback_verdict_policy(
                        ai_verdict,
                        (),
                        fallback_active=noneditable_context_fallback,
                        required_anchor_tokens=noneditable_fallback_anchor_tokens,
                        assertion_complete=noneditable_fallback_assertion_complete,
                    )
                else:
                    evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
                    secondary_groups = filter_reasoning_evidence_dossier_by_role(
                        evidence_dossier,
                        VerificationEvidence.EvidenceRole.SECONDARY,
                    )
                    include_deferred_gfc = bool(
                        secondary_groups
                        and gfc_claims
                        and is_relevant
                        and not gfc_evidence_assessed
                    )
                    assessment_groups = (
                        filter_reasoning_evidence_dossier_by_roles(
                            evidence_dossier,
                            (
                                VerificationEvidence.EvidenceRole.FACT_CHECK,
                                VerificationEvidence.EvidenceRole.SECONDARY,
                            ),
                        )
                        if include_deferred_gfc
                        else secondary_groups
                    )
                    if assessment_groups:
                        if not _verification_checkpoint(
                            run,
                            VerificationRun.ProgressStage.REVIEWING_EVIDENCE,
                        ):
                            outcome = "cancelled"
                            return
                        _assess_and_persist_reasoning_evidence(
                            cleaned_claim,
                            assessment_groups,
                            claim_id,
                            stage_prefix="tavily",
                            **(
                                {"material_scope_hardening": True}
                                if is_text_claim
                                else {}
                            ),
                        )
                        if not _verification_checkpoint(run):
                            outcome = "cancelled"
                            return
                        evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
                        secondary_groups = filter_reasoning_evidence_dossier_by_role(
                            evidence_dossier,
                            VerificationEvidence.EvidenceRole.SECONDARY,
                        )
                        if _attempt_satire_provenance_enrichment(
                            cleaned_claim=cleaned_claim,
                            claim_id=claim_id,
                            run=run,
                            secondary_groups=secondary_groups,
                            is_text_claim=is_text_claim,
                        ):
                            evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
                            secondary_groups = filter_reasoning_evidence_dossier_by_role(
                                evidence_dossier,
                                VerificationEvidence.EvidenceRole.SECONDARY,
                            )
                        if include_deferred_gfc:
                            fact_check_groups = filter_reasoning_evidence_dossier_by_role(
                                evidence_dossier,
                                VerificationEvidence.EvidenceRole.FACT_CHECK,
                            )
                            gfc_evidence_assessed = bool(fact_check_groups)
                    evaluation_groups = (
                        filter_reasoning_evidence_dossier_by_roles(
                            evidence_dossier,
                            (
                                VerificationEvidence.EvidenceRole.FACT_CHECK,
                                VerificationEvidence.EvidenceRole.SECONDARY,
                            ),
                        )
                        if gfc_evidence_assessed
                        else secondary_groups
                    )
                    structured_misleading_enrichment_missing = bool(
                        requires_structured_misleading_enrichment
                        and not secondary_groups
                    )
                    if structured_misleading_enrichment_missing:
                        _log_stage(
                            claim_id,
                            "structured_misleading_enrichment_unavailable",
                            tavily_eval_started_at,
                            outcome="no_persisted_secondary_evidence",
                        )
                        evidence_context = ""
                    else:
                        evidence_context = _render_bounded_persisted_evidence_context(
                            evaluation_groups, cleaned_claim, article_stance
                        )
                    if evidence_context:
                        if not _verification_checkpoint(
                            run,
                            VerificationRun.ProgressStage.FINALIZING_RESULT,
                        ):
                            outcome = "cancelled"
                            return
                        evaluator_invoked = True
                        ai_verdict = (
                            _evaluate_persisted_with_official_rating_policy(
                                cleaned_claim,
                                evidence_context,
                                article_stance,
                                official_rating_policy,
                                evidence_groups=evaluation_groups,
                            )
                            if gfc_evidence_assessed
                            else evaluate_claim_with_persisted_evidence(
                                cleaned_claim,
                                evidence_context,
                                article_stance,
                                evidence_groups=evaluation_groups,
                            )
                        )
                        ai_verdict = calibrate_verdict_confidence(
                            ai_verdict,
                            evaluation_groups,
                        )
                        if (
                            is_text_claim
                            and not (
                                gfc_evidence_assessed
                                and official_rating_policy["resolution"]
                                == OFFICIAL_FACT_CHECK_RESOLUTION_FAKE_CONFLICT
                                and ai_verdict.get("verdict") == "FAKE"
                            )
                        ):
                            ai_verdict = enforce_decisive_evidence_support(
                                ai_verdict,
                                evaluation_groups,
                                fail_on_completed_low_quality=True,
                            )
                        elif (
                            is_text_claim and gfc_evidence_assessed
                            and official_rating_policy["resolution"] == OFFICIAL_FACT_CHECK_RESOLUTION_FAKE_CONFLICT
                            and ai_verdict.get("verdict") == "FAKE"
                        ):
                            capture_guard(ai_verdict, ai_verdict, code="DECISIVE_SUPPORT",
                                          status="SKIPPED_OFFICIAL_RATING")
                        ai_verdict = _apply_noneditable_fallback_verdict_policy(
                            ai_verdict,
                            evaluation_groups,
                            fallback_active=noneditable_context_fallback,
                            required_anchor_tokens=noneditable_fallback_anchor_tokens,
                            assertion_complete=noneditable_fallback_assertion_complete,
                        )
                    else:
                        _log_stage(
                            claim_id,
                            "tavily_persisted_evidence_unavailable",
                            tavily_eval_started_at,
                            verification_run_id=run.pk,
                        )
                        ai_verdict = capture_origin({
                            "reasoning": (
                                "No persisted Tavily evidence was available for evaluation."
                            ),
                            "verdict": "UNVERIFIED",
                            "summary": (
                                "Could not retrieve persisted evidence to verify the claim."
                            ),
                            "confidence_score": 0,
                            "score_context": (
                                "No persisted secondary evidence was available for verification."
                            ),
                        }, "FALLBACK_ZERO", "NO_PERSISTED_EVIDENCE")

                if run is not None:
                    if not _verification_checkpoint(run):
                        outcome = "cancelled"
                        return
                    ai_verdict = _attempt_primary_source_recovery(
                        initial_result=ai_verdict,
                        cleaned_claim=cleaned_claim,
                        claim_id=claim_id,
                        run=run,
                        article_stance=article_stance,
                        official_rating_policy=official_rating_policy,
                        gfc_evidence_assessed=gfc_evidence_assessed,
                        is_text_claim=is_text_claim,
                        normal_tavily_had_results=bool(tavily_results),
                        noneditable_context_fallback=noneditable_context_fallback,
                        required_anchor_tokens=noneditable_fallback_anchor_tokens,
                        assertion_complete=noneditable_fallback_assertion_complete,
                        pipeline_started_at=pipeline_started_at,
                    )

                if evaluator_invoked:
                    _log_stage(
                        claim_id,
                        "tavily_llm_evaluation",
                        tavily_eval_started_at,
                        verdict=ai_verdict.get("verdict"),
                    )
                # Keep visible source cards aligned with every persisted role
                # that reached the final evaluator.
                if run is not None:
                    report_sources = []
                    if gfc_evidence_assessed:
                        report_sources.extend(
                            persisted_evidence_source_previews(
                                run, VerificationEvidence.EvidenceRole.FACT_CHECK,
                            )
                        )
                    report_sources.extend(
                        persisted_evidence_source_previews(
                            run, VerificationEvidence.EvidenceRole.SECONDARY,
                        )
                    )
                else:
                    report_sources = source_urls
                save_started_at = time.perf_counter()
                _save_claim(
                    claim_id,
                    ai_verdict,
                    "Live Web Search",
                    cleaned_claim,
                    report_sources,
                    **(
                        {
                            "related_proposition": cleaned_claim,
                            "related_candidate": related_candidate,
                        }
                        if is_image_claim else {}
                    ),
                )
                _log_stage(
                    claim_id,
                    "save_claim",
                    save_started_at,
                    source_type="Live Web Search",
                )
                outcome = "completed_tavily"
                selected_verdict = (
                    ai_verdict.get("verdict") if isinstance(ai_verdict, dict) else None
                )

        except ClaimGateError as e:
            pipeline_error = e
            outcome = "claim_gate_failed"
            logger.error("ClaimGate processing failed for claim %s.", claim_id)
            raise

        except ClaimPersistenceError as e:
            pipeline_error = e
            outcome = "claim_persistence_failed"
            logger.error("Claim persistence failed for claim %s.", claim_id)
            raise

        except LLMProviderUnavailableError as e:
            pipeline_error = e
            outcome = "final_evaluator_unavailable"
            logger.error(
                "Final evaluator unavailable for claim %s.",
                claim_id,
            )
            raise

        except EvidenceRetrievalUnavailableError as e:
            pipeline_error = e
            outcome = "evidence_retrieval_failed"
            logger.error(
                "Required evidence retrieval unavailable for claim %s.",
                claim_id,
            )
            raise

        # This catches other catastrophic errors. Lifecycle status, not a
        # synthetic factual verdict, represents an incomplete verification.
        except Exception as e:
            pipeline_error = e
            outcome = "fatal_error"
            logger.error("Core Fact Check Fatal Error for claim %s: %s", claim_id, e)
        finally:
            _log_stage(
                claim_id,
                "core_text_pipeline_total",
                pipeline_started_at,
                outcome=outcome,
            )
    except BaseException as exc:
        # Dedup errors historically propagate; retain that behavior and their cause.
        if pipeline_error is None:
            pipeline_error = exc
        runtime_error_propagating = True
        raise
    finally:
        # Keep lifecycle storage errors outside all provider fallback handlers.
        # This is the only terminal dispatch, including for early cache returns.
        if run is not None:
            try:
                if _finalize_requested_cancellation(run):
                    pass
                elif pipeline_error is not None:
                    if isinstance(pipeline_error, ClaimGateError):
                        fail_verification_run(
                            run,
                            failure_stage="claim_gate",
                            failure_code="CLAIM_GATE_FAILED",
                            failure_message=(
                                f"ClaimGate processing failed for claim {claim_id}."
                            ),
                        )
                    elif isinstance(pipeline_error, ClaimPersistenceError):
                        fail_verification_run(
                            run,
                            failure_stage="claim_persistence",
                            failure_code="CLAIM_SAVE_FAILED",
                            failure_message=(
                                f"Claim persistence failed for claim {claim_id}."
                            ),
                        )
                    elif isinstance(pipeline_error, LLMProviderUnavailableError):
                        fail_verification_run(
                            run,
                            failure_stage="final_evaluator",
                            failure_code="LLM_UNAVAILABLE",
                            failure_message=str(pipeline_error),
                        )
                    elif isinstance(pipeline_error, EvidenceRetrievalUnavailableError):
                        fail_verification_run(
                            run,
                            failure_stage="evidence_retrieval",
                            failure_code="EVIDENCE_RETRIEVAL_FAILED",
                            failure_message=str(pipeline_error),
                        )
                    else:
                        fail_verification_run(
                            run,
                            failure_stage="core_text_pipeline",
                            failure_code="UNHANDLED_EXCEPTION",
                            failure_message=str(pipeline_error),
                        )
                elif published_resolution or selected_verdict in (
                    "FACT",
                    "FAKE",
                    "MISLEADING",
                    "SATIRE",
                ):
                    complete_verification_run(run)
                else:
                    abstain_verification_run(
                        run,
                        abstention_reason=(
                            VerificationRun.AbstentionReason.OUT_OF_SCOPE
                            if selected_verdict == "OUT_OF_SCOPE"
                            else (
                                VerificationRun.AbstentionReason.INSUFFICIENT_CONTEXT
                                if selected_verdict == "INSUFFICIENT_CONTEXT"
                                else None
                            )
                        ),
                    )
            except Exception:
                if not runtime_error_propagating:
                    raise
                logger.exception(
                    "VerificationRun finalization failed for claim %s; "
                    "preserving the original runtime exception",
                    claim_id,
                )


def _validate_url_worker_safety(url, claim_id, run):
    """Revalidate queued URL work before any extraction provider sees the URL.

    The API endpoint performs the same policy and reputation checks before
    queueing. Repeating them here protects stale tasks, direct task invocation,
    and future enqueue paths that could otherwise bypass the HTTP boundary.
    Reputation-provider outages remain fail-open, matching the endpoint.
    """
    safety_started_at = time.perf_counter()
    safe_url, url_error = validate_public_url(url)
    if url_error:
        logger.warning(
            "URL worker safety policy blocked claim %s: %s",
            claim_id,
            url_error,
        )
        _log_stage(
            claim_id,
            "url_safety_check",
            safety_started_at,
            outcome="blocked_policy",
        )
        if run is not None and not _finalize_requested_cancellation(run):
            fail_verification_run(
                run,
                failure_stage="url_safety",
                failure_code="URL_POLICY_BLOCKED",
                failure_message="The submitted URL does not meet URL safety policy.",
            )
        return None

    reputation = check_url_threat_reputation(safe_url)
    reputation_status = str(reputation.get("status") or "UNKNOWN").upper()
    provider = str(reputation.get("provider") or "")[:64]

    if reputation_status == "UNSAFE":
        threat_types = [
            str(value)[:64]
            for value in (reputation.get("threat_types") or [])
            if value
        ]
        logger.warning(
            "URL worker reputation check blocked claim %s; threat_types=%s",
            claim_id,
            threat_types,
        )
        _log_stage(
            claim_id,
            "url_safety_check",
            safety_started_at,
            outcome="blocked_known_threat",
            provider=provider,
            threat_types=threat_types,
        )
        if run is not None and not _finalize_requested_cancellation(run):
            fail_verification_run(
                run,
                failure_stage="url_safety",
                failure_code="URL_KNOWN_THREAT",
                failure_message="The submitted URL is flagged for a known security threat.",
            )
        return None

    _log_stage(
        claim_id,
        "url_safety_check",
        safety_started_at,
        outcome=(
            "no_known_threats"
            if reputation_status == "SAFE"
            else "check_unavailable"
        ),
        provider=provider,
    )
    if reputation_status != "SAFE":
        logger.info(
            "URL worker reputation check unavailable for claim %s; continuing.",
            claim_id,
        )
    return safe_url


# URL PIPELINE
@shared_task
@verification_telemetry_scope()
@llm_provider_scope()
@confidence_capture_scope()
def url_fact_check_process(
    url,
    claim_id,
    triggered_by_id=None,
    verification_run_id=None,
):
    pipeline_started_at = time.perf_counter()
    outcome = "completed"

    # API-created runs let the extension cancel before extraction starts.
    # Direct task/test invocation still falls back to creating a run here.
    run = _load_or_start_verification_run(
        claim_id,
        triggered_by_id=triggered_by_id,
        verification_run_id=verification_run_id,
    )
    if run is not None and run.status == VerificationRun.Status.CANCELLED:
        return
    if not _verification_checkpoint(
        run,
        VerificationRun.ProgressStage.UNDERSTANDING_CLAIM,
    ):
        return

    safe_url = _validate_url_worker_safety(url, claim_id, run)
    if safe_url is None:
        _log_stage(
            claim_id,
            "url_task_total",
            pipeline_started_at,
            outcome="url_safety_blocked",
        )
        return
    url = safe_url

    # Step 1 — Extract and clean text from URL
    url_extract_started_at = time.perf_counter()
    try:
        response = requests.post(
            "https://api.tavily.com/extract",
            headers={"Authorization": f"Bearer {os.environ.get('TAVILY_API_KEY')}"},
            json={"urls": [url]},
            timeout=TAVILY_EXTRACT_TIMEOUT_SEC,
        )
        tavily_data = response.json()
        _log_stage(
            claim_id,
            "tavily_extract",
            url_extract_started_at,
            status_code=response.status_code,
            has_results=bool(tavily_data.get("results")),
        )

        if not tavily_data.get("results"):
            outcome = "url_extract_empty_failed"
            if run is not None and not _finalize_requested_cancellation(run):
                fail_verification_run(
                    run,
                    failure_stage="url_extraction",
                    failure_code="URL_EXTRACTION_EMPTY",
                    failure_message="No extractable article content was returned.",
                )
            _log_stage(claim_id, "url_task_total", pipeline_started_at, outcome=outcome)
            return

        raw_text = tavily_data["results"][0]["raw_content"]
        cleaned_text = clean_extracted_text(raw_text)
        if not _verification_checkpoint(run):
            outcome = "cancelled"
            return

    except Exception as e:
        logger.error("URL extraction error for claim %s: %s", claim_id, e)
        _log_stage(
            claim_id, "url_extract_failed", url_extract_started_at,
            error=type(e).__name__,
        )
        outcome = "url_extraction_failed"
        if run is not None and not _finalize_requested_cancellation(run):
            fail_verification_run(
                run,
                failure_stage="url_extraction",
                failure_code="URL_EXTRACTION_FAILED",
                failure_message="URL content extraction failed.",
            )
        _log_stage(claim_id, "url_task_total", pipeline_started_at, outcome=outcome)
        return

    selected_verdict = None
    published_resolution = False
    noneditable_context_fallback = False
    noneditable_fallback_anchor_tokens = ()
    noneditable_fallback_assertion_complete = True
    pipeline_error = None
    runtime_error_propagating = False
    try:
        # Navigation-only/empty extractions cannot support a factual verdict.
        # Preserve the URL and abstain without spending claim-gate or search quota.
        if not cleaned_text or not cleaned_text.strip():
            outcome = "url_content_insufficient"
            _log_stage(claim_id, "url_content_insufficient", pipeline_started_at)
            return

        query_extract_started_at = time.perf_counter()
        result = extract_search_query(cleaned_text, url)
        _log_stage(claim_id, "extract_search_query", query_extract_started_at)

        cleaned_claim = result.get("cleaned_claim")
        search_query = result.get("search_query")
        search_queries = _claim_gate_retrieval_queries(result)
        article_stance = result.get("article_stance", "NEUTRAL")

        # Step 2 — claimability gate
        if not isinstance(cleaned_claim, str) or not cleaned_claim.strip():
            logger.info("Claim %s has no usable gated claim.", claim_id)
            outcome = "url_content_insufficient"
            _log_stage(claim_id, "url_task_total", pipeline_started_at, outcome=outcome)
            return

        if cleaned_claim == "OUT_OF_SCOPE":
            logger.info("Claim %s was gated as out of scope.", claim_id)
            _set_claimability_status(
                claim_id,
                Claim.ClaimabilityStatus.OUT_OF_SCOPE,
            )
            outcome = "abstained_out_of_scope"
            selected_verdict = "OUT_OF_SCOPE"
            _log_stage(claim_id, "url_task_total", pipeline_started_at, outcome=outcome)
            return

        if cleaned_claim == "INSUFFICIENT_CONTEXT":
            fallback_started_at = time.perf_counter()
            initial_stance = article_stance
            fallback_result = extract_source_bounded_noneditable_claim(
                cleaned_text,
                source_kind="URL",
            )
            noneditable_context_fallback = True
            noneditable_fallback_anchor_tokens = tuple(
                fallback_result.get("_material_anchor_tokens") or ()
            )
            noneditable_fallback_assertion_complete = bool(
                fallback_result.get("_assertion_complete")
            )
            cleaned_claim = fallback_result.get("cleaned_claim")
            search_query = fallback_result.get("search_query")
            search_queries = _claim_gate_retrieval_queries(fallback_result)
            article_stance = (
                "SATIRE"
                if initial_stance == "SATIRE"
                else fallback_result.get("article_stance", initial_stance)
            )
            _log_stage(
                claim_id,
                "url_context_fallback",
                fallback_started_at,
                outcome=cleaned_claim,
                query_count=len(search_queries),
            )

            if cleaned_claim == "OUT_OF_SCOPE":
                logger.info(
                    "URL claim %s was gated as out of scope by fallback.",
                    claim_id,
                )
                _set_claimability_status(
                    claim_id,
                    Claim.ClaimabilityStatus.OUT_OF_SCOPE,
                )
                outcome = "abstained_out_of_scope"
                selected_verdict = "OUT_OF_SCOPE"
                _log_stage(
                    claim_id,
                    "url_task_total",
                    pipeline_started_at,
                    outcome=outcome,
                )
                return

            if (
                cleaned_claim == "INSUFFICIENT_CONTEXT"
                or not search_queries
            ):
                _save_context_limited_unverified(
                    claim_id,
                    cleaned_text,
                    source_kind="URL",
                )
                outcome = "context_fallback_unverified"
                selected_verdict = "UNVERIFIED"
                _log_stage(
                    claim_id,
                    "url_task_total",
                    pipeline_started_at,
                    outcome=outcome,
                )
                return

        _set_claimability_status(
            claim_id,
            Claim.ClaimabilityStatus.CLAIMABLE,
        )
        _persist_subject_classification_input(claim_id, cleaned_claim)
        target_claim = Claim.objects.filter(id=claim_id).first()

        # Human publication authority precedes automated SATIRE classification.
        if not _verification_checkpoint(
            run,
            VerificationRun.ProgressStage.CHECKING_FACT_CHECKS,
        ):
            outcome = "cancelled"
            return
        if _resolve_exact_published_claim(
            target_claim,
            cleaned_claim,
            schedule_classification=False,
        ):
            published_resolution = True
            return

        related_candidate = None
        vault_match = search_official_vault(
            cleaned_claim,
            target_claim=target_claim,
        )
        if vault_match:
            logger.info("Vault match found for URL claim %s!", claim_id)
            if _resolve_equivalent_published_claim(
                target_claim,
                cleaned_claim,
                vault_match,
                schedule_classification=False,
            ):
                published_resolution = True
                return
            related_candidate = vault_match
            _log_stage(
                claim_id, "url_vault_related_validation_deferred",
                time.perf_counter(), outcome="awaiting_primary_result",
            )
            # URL candidates that fail authority are context-only candidates;
            # normal GFC/Tavily verification must continue.
            vault_match = None

        if article_stance == "SATIRE":
            _save_claim(
                claim_id,
                capture_origin({
                    "verdict": "SATIRE",
                    "summary": (
                            "The submitted content comes from a configured satire or parody publication, "
                            "so its claims are presented as parody rather than factual reporting. "
                            "The SATIRE classification is based on the submitted source's known provenance, "
                            "not on whether individual exaggerated details resemble real events."
                        ),
                    "confidence_score": 95,
                    "score_context": (
                        "Submitted URL matches configured satire-source provenance; "
                        "final confidence is 95%."
                    ),
                }, "RULE_ASSIGNED", "SATIRE_URL_SHORTCUT"),
                "Satire Detection",
                cleaned_claim,
                url,
                related_proposition=cleaned_claim,
                related_candidate=related_candidate,
            )
            outcome = "satire_stance_shortcut"
            selected_verdict = "SATIRE"
            _log_stage(claim_id, "url_task_total", pipeline_started_at, outcome=outcome)
            return

        # Step 3 — Try GFC first; only proposition-covering decisive evidence is terminal
        if not _verification_checkpoint(
            run,
            VerificationRun.ProgressStage.CHECKING_FACT_CHECKS,
        ):
            outcome = "cancelled"
            return
        gfc_started_at = time.perf_counter()
        gfc_claims = []
        is_relevant = False
        gfc_terminally_sufficient = False
        gfc_coverage_reason_code = "NO_RELEVANT_CANDIDATE"
        gfc_evidence_assessed = False
        official_rating_policy = {
            "resolution": OFFICIAL_FACT_CHECK_RESOLUTION_NONE,
            "satire_evidence_ids": (),
            "misleading_evidence_ids": (),
            "false_evidence_ids": (),
        }
        precheck_fact_check_groups = ()

        try:
            gfc_data = _retrieve_and_ingest_gfc_queries(
                search_queries,
                claim_id,
                stage_prefix="url_",
                verification_run=run,
            )
            if not _verification_checkpoint(run):
                outcome = "cancelled"
                return

            gfc_claims = gfc_data.get(
                "claims",
                [],
            )
            _log_stage(
                claim_id,
                "url_gfc_search",
                gfc_started_at,
                claims=len(gfc_claims),
            )

            rating_policy_logged = False
            if gfc_claims and run is not None:
                evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
                precheck_fact_check_groups = (
                    filter_reasoning_evidence_dossier_by_role(
                        evidence_dossier,
                        VerificationEvidence.EvidenceRole.FACT_CHECK,
                    )
                )
                if precheck_fact_check_groups:
                    official_rating_started_at = time.perf_counter()
                    official_rating_policy = (
                        _resolve_official_fact_check_rating_policy(
                            cleaned_claim,
                            precheck_fact_check_groups,
                        )
                    )
                    if _official_rating_policy_has_signal(
                        official_rating_policy
                    ):
                        _log_stage(
                            claim_id,
                            "url_gfc_official_rating_resolution",
                            official_rating_started_at,
                            resolution=official_rating_policy["resolution"],
                        )
                        rating_policy_logged = True

            if gfc_claims:
                coverage_started_at = time.perf_counter()
                reviewed_claims = [
                    claim_data.get("text", "")
                    for claim_data in gfc_claims[:5]
                    if isinstance(claim_data, dict)
                ]
                coverage = None
                if not _official_rating_policy_has_signal(
                    official_rating_policy
                ):
                    coverage = assess_fact_check_proposition_coverage(
                        cleaned_claim,
                        reviewed_claims,
                    )
                    if precheck_fact_check_groups:
                        official_rating_started_at = time.perf_counter()
                        official_rating_policy = (
                            _resolve_official_fact_check_rating_policy(
                                cleaned_claim,
                                precheck_fact_check_groups,
                                coverage=coverage,
                            )
                        )
                        if not rating_policy_logged:
                            _log_stage(
                                claim_id,
                                "url_gfc_official_rating_resolution",
                                official_rating_started_at,
                                resolution=official_rating_policy["resolution"],
                            )
                            rating_policy_logged = True

                if (
                    official_rating_policy["resolution"]
                    != OFFICIAL_FACT_CHECK_RESOLUTION_NONE
                ):
                    is_relevant = True
                    gfc_terminally_sufficient = True
                    gfc_coverage_reason_code = "EXACT_OR_EQUIVALENT_COVERAGE"
                    coverage_candidate_count = (
                        coverage["candidate_count"]
                        if coverage is not None
                        else len(reviewed_claims)
                    )
                    coverage_relevant_count = (
                        coverage["relevant_candidate_count"]
                        if coverage is not None
                        else 1
                    )
                    coverage_covered_count = (
                        coverage["covered_candidate_count"]
                        if coverage is not None
                        else 1
                    )
                    _log_stage(
                        claim_id,
                        "url_gfc_relevance_bypassed",
                        time.perf_counter(),
                        outcome="official_rating_resolution",
                        resolution=official_rating_policy["resolution"],
                    )
                elif official_rating_policy["misleading_evidence_ids"]:
                    # A proposition-covering structured Misleading rating is a
                    # context signal only. Enrich before final arbitration.
                    is_relevant = True
                    gfc_terminally_sufficient = False
                    gfc_coverage_reason_code = "EXACT_OR_EQUIVALENT_COVERAGE"
                    coverage_candidate_count = (
                        coverage["candidate_count"]
                        if coverage is not None
                        else len(reviewed_claims)
                    )
                    coverage_relevant_count = (
                        coverage["relevant_candidate_count"]
                        if coverage is not None
                        else 1
                    )
                    coverage_covered_count = (
                        coverage["covered_candidate_count"]
                        if coverage is not None
                        else 1
                    )
                    _log_stage(
                        claim_id,
                        "url_gfc_relevance_bypassed",
                        time.perf_counter(),
                        outcome="structured_misleading_signal",
                        resolution=official_rating_policy["resolution"],
                    )
                else:
                    if coverage is None:
                        coverage = assess_fact_check_proposition_coverage(
                            cleaned_claim,
                            reviewed_claims,
                        )
                    is_relevant = coverage["relevant_candidate_count"] > 0
                    gfc_terminally_sufficient = coverage["terminally_sufficient"]
                    gfc_coverage_reason_code = coverage["reason_code"]
                    coverage_candidate_count = coverage["candidate_count"]
                    coverage_relevant_count = coverage[
                        "relevant_candidate_count"
                    ]
                    coverage_covered_count = coverage["covered_candidate_count"]
                _log_stage(
                    claim_id,
                    "url_gfc_proposition_coverage_check",
                    coverage_started_at,
                    candidate_count=coverage_candidate_count,
                    relevant_candidate_count=coverage_relevant_count,
                    covered_candidate_count=coverage_covered_count,
                    terminally_sufficient=gfc_terminally_sufficient,
                    reason_code=gfc_coverage_reason_code,
                )
        except Exception as e:
            _log_stage(claim_id, "url_gfc_failed", gfc_started_at, error=str(e)[:120])
            logger.error("GFC error for claim %s: %s", claim_id, e)

        requires_structured_misleading_enrichment = (
            _requires_structured_misleading_enrichment(
                official_rating_policy,
                gfc_terminally_sufficient=gfc_terminally_sufficient,
            )
        )

        if gfc_claims and is_relevant:
            gfc_eval_started_at = time.perf_counter()
            evaluation_completed = False
            gfc_evaluation_deferred = bool(
                run is not None
                and (
                    requires_structured_misleading_enrichment
                    or not gfc_terminally_sufficient
                )
            )
            if run is None:
                try:
                    ai_verdict = evaluate_url_claim_with_gfc(
                        cleaned_claim,
                        gfc_data,
                        article_stance,
                    )
                    ai_verdict = _apply_noneditable_fallback_verdict_policy(
                        ai_verdict,
                        (),
                        fallback_active=noneditable_context_fallback,
                        required_anchor_tokens=noneditable_fallback_anchor_tokens,
                        assertion_complete=noneditable_fallback_assertion_complete,
                    )
                except Exception as e:
                    _log_stage(
                        claim_id,
                        "url_gfc_failed",
                        gfc_started_at,
                        error=str(e)[:120],
                    )
                    logger.error("GFC error for claim %s: %s", claim_id, e)
                else:
                    evaluation_completed = True
            else:
                fact_check_groups = precheck_fact_check_groups
                if not fact_check_groups:
                    evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
                    fact_check_groups = filter_reasoning_evidence_dossier_by_role(
                        evidence_dossier,
                        VerificationEvidence.EvidenceRole.FACT_CHECK,
                    )
                if fact_check_groups and not gfc_evaluation_deferred:
                    if not _verification_checkpoint(
                        run,
                        VerificationRun.ProgressStage.REVIEWING_EVIDENCE,
                    ):
                        outcome = "cancelled"
                        return
                    _assess_and_persist_reasoning_evidence(
                        cleaned_claim,
                        fact_check_groups,
                        claim_id,
                        stage_prefix="url_gfc",
                    )
                    if not _verification_checkpoint(run):
                        outcome = "cancelled"
                        return
                    gfc_evidence_assessed = True
                    evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
                    fact_check_groups = filter_reasoning_evidence_dossier_by_role(
                        evidence_dossier,
                        VerificationEvidence.EvidenceRole.FACT_CHECK,
                    )
                evidence_context = _render_bounded_persisted_evidence_context(
                    fact_check_groups, cleaned_claim, article_stance
                )
                if gfc_evaluation_deferred:
                    _log_stage(
                        claim_id,
                        "url_gfc_final_evaluation_skipped",
                        gfc_eval_started_at,
                        reason=(
                            "structured_misleading_requires_enrichment"
                            if requires_structured_misleading_enrichment
                            else "nonterminal_gfc_requires_enrichment"
                        ),
                        terminally_sufficient=gfc_terminally_sufficient,
                    )
                elif evidence_context:
                    if not _verification_checkpoint(
                        run,
                        VerificationRun.ProgressStage.FINALIZING_RESULT,
                    ):
                        outcome = "cancelled"
                        return
                    try:
                        ai_verdict = _evaluate_persisted_with_official_rating_policy(
                            cleaned_claim,
                            evidence_context,
                            article_stance,
                            official_rating_policy,
                            evidence_groups=fact_check_groups,
                        )
                        ai_verdict = calibrate_verdict_confidence(
                            ai_verdict,
                            fact_check_groups,
                        )
                        ai_verdict = _apply_noneditable_fallback_verdict_policy(
                            ai_verdict,
                            fact_check_groups,
                            fallback_active=noneditable_context_fallback,
                        required_anchor_tokens=noneditable_fallback_anchor_tokens,
                        assertion_complete=noneditable_fallback_assertion_complete,
                        )
                    except LLMProviderUnavailableError:
                        raise
                    except Exception as e:
                        _log_stage(
                            claim_id,
                            "url_gfc_llm_evaluation_failed",
                            gfc_eval_started_at,
                            error=str(e)[:120],
                        )
                        logger.error(
                            "URL GFC persisted-evidence evaluation failed "
                            "for claim %s: %s",
                            claim_id,
                            e,
                        )
                    else:
                        evaluation_completed = True
                else:
                    _log_stage(
                        claim_id,
                        "url_gfc_persisted_evidence_unavailable",
                        gfc_eval_started_at,
                        verification_run_id=run.pk,
                    )

            if gfc_evaluation_deferred:
                _log_stage(
                    claim_id,
                    "url_gfc_continued_to_tavily",
                    gfc_eval_started_at,
                    gfc_verdict=None,
                    terminally_sufficient=gfc_terminally_sufficient,
                    reason_code=gfc_coverage_reason_code,
                    evaluation=(
                        "deferred_for_structured_misleading_enrichment"
                        if requires_structured_misleading_enrichment
                        else "deferred_for_nonterminal_gfc_enrichment"
                    ),
                )
            elif evaluation_completed:
                _log_stage(
                    claim_id,
                    "url_gfc_llm_evaluation",
                    gfc_eval_started_at,
                    verdict=ai_verdict.get("verdict"),
                )
                gfc_candidate_verdict = (
                    ai_verdict.get("verdict")
                    if isinstance(ai_verdict, dict)
                    else None
                )
                if (
                    gfc_terminally_sufficient
                    and gfc_candidate_verdict
                    in {"FACT", "FAKE", "MISLEADING", "SATIRE"}
                ):
                    source_urls = []
                    for claim_data in gfc_claims[:3]:
                        review_url = claim_data.get("claimReview", [{}])[0].get(
                            "url", ""
                        )
                        if review_url:
                            source_urls.append(review_url)

                    # The URL report projects persisted FACT_CHECK evidence
                    # only when GFC is terminally proposition-covering.
                    report_sources = (
                        persisted_evidence_source_previews(
                            run, VerificationEvidence.EvidenceRole.FACT_CHECK,
                        ) if run is not None else source_urls
                    )
                    save_started_at = time.perf_counter()
                    _save_claim(
                        claim_id,
                        ai_verdict,
                        "Official Fact Check",
                        cleaned_claim,
                        report_sources,
                        related_proposition=cleaned_claim,
                        related_candidate=related_candidate,
                    )
                    _log_stage(
                        claim_id,
                        "save_claim",
                        save_started_at,
                        source_type="Official Fact Check",
                    )
                    outcome = "completed_gfc"
                    selected_verdict = gfc_candidate_verdict
                    _log_stage(
                        claim_id, "url_task_total", pipeline_started_at, outcome=outcome
                    )
                    return

                _log_stage(
                    claim_id,
                    "url_gfc_continued_to_tavily",
                    gfc_eval_started_at,
                    gfc_verdict=gfc_candidate_verdict,
                    terminally_sufficient=gfc_terminally_sufficient,
                    reason_code=gfc_coverage_reason_code,
                )

        # Step 4 — Fallback to Tavily web search
        if not _verification_checkpoint(
            run,
            VerificationRun.ProgressStage.SEARCHING_SOURCES,
        ):
            outcome = "cancelled"
            return
        tavily_search_started_at = time.perf_counter()
        try:
            search_response = _retrieve_and_ingest_tavily_queries(
                [query[:300] for query in search_queries],
                claim_id,
                stage_prefix="url_",
                verification_run=run,
            )
            if not _verification_checkpoint(run):
                outcome = "cancelled"
                return
        except Exception as e:
            _log_stage(
                claim_id,
                "url_tavily_failed",
                tavily_search_started_at,
                error=str(e)[:120],
            )
            logger.error("Tavily search error for claim %s: %s", claim_id, e)
            raise EvidenceRetrievalUnavailableError(
                "Required Tavily evidence retrieval failed."
            ) from e
        else:
            tavily_results = search_response.get("results", [])
            _log_stage(
                claim_id,
                "url_tavily_search",
                tavily_search_started_at,
                results=len(tavily_results),
            )

            source_urls = [
                {
                    "url": result.get("url"),
                    "title": result.get("title", "External Source"),
                    "snippet": result.get("content", "")[:250] + "...",
                }
                for result in tavily_results[:3]
                if result.get("url")
            ]

            tavily_eval_started_at = time.perf_counter()
            evaluator_invoked = False
            if run is None:
                tavily_answer = search_response.get(
                    "answer", "No additional web context found."
                )
                results_context = ""
                for index, result in enumerate(tavily_results[:3]):
                    results_context += (
                        f"Source {index + 1}: "
                        f"{result.get('title', 'No Title')}\n"
                        f"URL: {result.get('url', '')}\n"
                        f"Content: {result.get('content', '')}\n\n"
                    )
                combined_context = (
                    "Original URL Content to Verify "
                    "(Do NOT use this as evidence to prove itself):\n"
                    f"{cleaned_text[:1500]}\n\nWeb Search Answer:\n{tavily_answer}\n\n"
                    f"Top Search Results:\n{results_context}"
                )
                evaluator_invoked = True
                try:
                    ai_verdict = evaluate_url_claim_with_tavily(
                        cleaned_claim,
                        combined_context,
                        article_stance,
                    )
                    ai_verdict = _apply_noneditable_fallback_verdict_policy(
                        ai_verdict,
                        (),
                        fallback_active=noneditable_context_fallback,
                        required_anchor_tokens=noneditable_fallback_anchor_tokens,
                        assertion_complete=noneditable_fallback_assertion_complete,
                    )
                except Exception as e:
                    _log_stage(
                        claim_id,
                        "url_tavily_failed",
                        tavily_search_started_at,
                        error=str(e)[:120],
                    )
                    logger.error("Tavily search error for claim %s: %s", claim_id, e)
                    _save_claim(
                        claim_id,
                        capture_origin({
                            "verdict": "UNVERIFIED",
                            "summary": (
                                "Could not retrieve relevant information "
                                "to verify the claim."
                            ),
                            "confidence_score": 0,
                        }, "FALLBACK_ZERO", "WEB_RETRIEVAL_FAILED"),
                        "Live Web Search",
                        cleaned_claim,
                        [],
                    )
                    outcome = "completed_tavily_fallback_unverified"
                    selected_verdict = "UNVERIFIED"
                    return
            else:
                evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
                secondary_groups = filter_reasoning_evidence_dossier_by_role(
                    evidence_dossier,
                    VerificationEvidence.EvidenceRole.SECONDARY,
                )
                include_deferred_gfc = bool(
                    secondary_groups
                    and gfc_claims
                    and is_relevant
                    and not gfc_evidence_assessed
                )
                assessment_groups = (
                    filter_reasoning_evidence_dossier_by_roles(
                        evidence_dossier,
                        (
                            VerificationEvidence.EvidenceRole.FACT_CHECK,
                            VerificationEvidence.EvidenceRole.SECONDARY,
                        ),
                    )
                    if include_deferred_gfc
                    else secondary_groups
                )
                if assessment_groups:
                    if not _verification_checkpoint(
                        run,
                        VerificationRun.ProgressStage.REVIEWING_EVIDENCE,
                    ):
                        outcome = "cancelled"
                        return
                    _assess_and_persist_reasoning_evidence(
                        cleaned_claim,
                        assessment_groups,
                        claim_id,
                        stage_prefix="url_tavily",
                    )
                    if not _verification_checkpoint(run):
                        outcome = "cancelled"
                        return
                    evidence_dossier = load_reasoning_evidence_dossier_for_run(run)
                    secondary_groups = filter_reasoning_evidence_dossier_by_role(
                        evidence_dossier,
                        VerificationEvidence.EvidenceRole.SECONDARY,
                    )
                    if include_deferred_gfc:
                        fact_check_groups = filter_reasoning_evidence_dossier_by_role(
                            evidence_dossier,
                            VerificationEvidence.EvidenceRole.FACT_CHECK,
                        )
                        gfc_evidence_assessed = bool(fact_check_groups)
                evaluation_groups = (
                    filter_reasoning_evidence_dossier_by_roles(
                        evidence_dossier,
                        (
                            VerificationEvidence.EvidenceRole.FACT_CHECK,
                            VerificationEvidence.EvidenceRole.SECONDARY,
                        ),
                    )
                    if gfc_evidence_assessed
                    else secondary_groups
                )
                structured_misleading_enrichment_missing = bool(
                    requires_structured_misleading_enrichment
                    and not secondary_groups
                )
                if structured_misleading_enrichment_missing:
                    _log_stage(
                        claim_id,
                        "url_structured_misleading_enrichment_unavailable",
                        tavily_eval_started_at,
                        outcome="no_persisted_secondary_evidence",
                    )
                    evidence_context = ""
                else:
                    evidence_context = _render_bounded_persisted_evidence_context(
                        evaluation_groups, cleaned_claim, article_stance
                    )
                if evidence_context:
                    if not _verification_checkpoint(
                        run,
                        VerificationRun.ProgressStage.FINALIZING_RESULT,
                    ):
                        outcome = "cancelled"
                        return
                    evaluator_invoked = True
                    ai_verdict = (
                        _evaluate_persisted_with_official_rating_policy(
                            cleaned_claim,
                            evidence_context,
                            article_stance,
                            official_rating_policy,
                            evidence_groups=evaluation_groups,
                        )
                        if gfc_evidence_assessed
                        else evaluate_claim_with_persisted_evidence(
                            cleaned_claim,
                            evidence_context,
                            article_stance,
                            evidence_groups=evaluation_groups,
                        )
                    )
                    ai_verdict = calibrate_verdict_confidence(
                        ai_verdict,
                        evaluation_groups,
                    )
                    if not (
                        gfc_evidence_assessed
                        and official_rating_policy["resolution"]
                        == OFFICIAL_FACT_CHECK_RESOLUTION_FAKE_CONFLICT
                        and ai_verdict.get("verdict") == "FAKE"
                    ):
                        ai_verdict = enforce_decisive_evidence_support(
                            ai_verdict,
                            evaluation_groups,
                            fail_on_completed_low_quality=True,
                        )
                    else:
                        capture_guard(ai_verdict, ai_verdict, code="DECISIVE_SUPPORT",
                                      status="SKIPPED_OFFICIAL_RATING")
                    ai_verdict = _apply_noneditable_fallback_verdict_policy(
                        ai_verdict,
                        evaluation_groups,
                        fallback_active=noneditable_context_fallback,
                        required_anchor_tokens=noneditable_fallback_anchor_tokens,
                        assertion_complete=noneditable_fallback_assertion_complete,
                    )
                else:
                    _log_stage(
                        claim_id,
                        "url_tavily_persisted_evidence_unavailable",
                        tavily_eval_started_at,
                        verification_run_id=run.pk,
                    )
                    ai_verdict = capture_origin({
                        "reasoning": (
                            "No persisted Tavily evidence was available for evaluation."
                        ),
                        "verdict": "UNVERIFIED",
                        "summary": (
                            "Could not retrieve persisted evidence to verify the claim."
                        ),
                        "confidence_score": 0,
                        "score_context": (
                            "No persisted secondary evidence was available for verification."
                        ),
                    }, "FALLBACK_ZERO", "NO_PERSISTED_EVIDENCE")

            if run is not None:
                if not _verification_checkpoint(run):
                    outcome = "cancelled"
                    return
                ai_verdict = _attempt_primary_source_recovery(
                    initial_result=ai_verdict,
                    cleaned_claim=cleaned_claim,
                    claim_id=claim_id,
                    run=run,
                    article_stance=article_stance,
                    official_rating_policy=official_rating_policy,
                    gfc_evidence_assessed=gfc_evidence_assessed,
                    is_text_claim=False,
                    enforce_decisive_support=True,
                    normal_tavily_had_results=bool(tavily_results),
                    noneditable_context_fallback=noneditable_context_fallback,
                    required_anchor_tokens=noneditable_fallback_anchor_tokens,
                    assertion_complete=noneditable_fallback_assertion_complete,
                    pipeline_started_at=pipeline_started_at,
                    stage_prefix="url_",
                )

            if evaluator_invoked:
                _log_stage(
                    claim_id,
                    "url_tavily_llm_evaluation",
                    tavily_eval_started_at,
                    verdict=ai_verdict.get("verdict"),
                )
            # Project the persisted roles that actually reached final evaluation.
            if run is not None:
                report_sources = []
                if gfc_evidence_assessed:
                    report_sources.extend(
                        persisted_evidence_source_previews(
                            run, VerificationEvidence.EvidenceRole.FACT_CHECK,
                        )
                    )
                report_sources.extend(
                    persisted_evidence_source_previews(
                        run, VerificationEvidence.EvidenceRole.SECONDARY,
                    )
                )
            else:
                report_sources = source_urls
            save_started_at = time.perf_counter()
            _save_claim(
                claim_id, ai_verdict, "Live Web Search", cleaned_claim,
                report_sources,
                related_proposition=cleaned_claim,
                related_candidate=related_candidate,
            )
            _log_stage(
                claim_id, "save_claim", save_started_at, source_type="Live Web Search"
            )
            outcome = "completed_tavily"
            selected_verdict = (
                ai_verdict.get("verdict") if isinstance(ai_verdict, dict) else None
            )
        finally:
            _log_stage(claim_id, "url_task_total", pipeline_started_at, outcome=outcome)

    except ClaimGateError as exc:
        pipeline_error = exc
        outcome = "claim_gate_failed"
        runtime_error_propagating = True
        logger.error("ClaimGate processing failed for claim %s.", claim_id)
        _log_stage(claim_id, "url_task_total", pipeline_started_at, outcome=outcome)
        raise
    except BaseException as exc:
        pipeline_error = exc
        runtime_error_propagating = True
        raise
    finally:
        # Finalize once, outside provider fallback handlers and across early returns.
        if run is not None:
            try:
                if _finalize_requested_cancellation(run):
                    pass
                elif pipeline_error is not None:
                    if isinstance(pipeline_error, ClaimGateError):
                        fail_verification_run(
                            run,
                            failure_stage="claim_gate",
                            failure_code="CLAIM_GATE_FAILED",
                            failure_message=(
                                f"ClaimGate processing failed for claim {claim_id}."
                            ),
                        )
                    elif isinstance(pipeline_error, ClaimPersistenceError):
                        fail_verification_run(
                            run,
                            failure_stage="claim_persistence",
                            failure_code="CLAIM_SAVE_FAILED",
                            failure_message=(
                                f"Claim persistence failed for claim {claim_id}."
                            ),
                        )
                    elif isinstance(pipeline_error, LLMProviderUnavailableError):
                        fail_verification_run(
                            run,
                            failure_stage="final_evaluator",
                            failure_code="LLM_UNAVAILABLE",
                            failure_message=str(pipeline_error),
                        )
                    elif isinstance(pipeline_error, EvidenceRetrievalUnavailableError):
                        fail_verification_run(
                            run,
                            failure_stage="evidence_retrieval",
                            failure_code="EVIDENCE_RETRIEVAL_FAILED",
                            failure_message=str(pipeline_error),
                        )
                    else:
                        fail_verification_run(
                            run,
                            failure_stage="url_fact_check_pipeline",
                            failure_code="UNHANDLED_EXCEPTION",
                            failure_message=str(pipeline_error),
                        )
                elif published_resolution or selected_verdict in (
                    "FACT",
                    "FAKE",
                    "MISLEADING",
                    "SATIRE",
                ):
                    complete_verification_run(run)
                else:
                    abstain_verification_run(
                        run,
                        abstention_reason=(
                            VerificationRun.AbstentionReason.OUT_OF_SCOPE
                            if selected_verdict == "OUT_OF_SCOPE"
                            else (
                                VerificationRun.AbstentionReason.INSUFFICIENT_CONTEXT
                                if selected_verdict == "INSUFFICIENT_CONTEXT"
                                else None
                            )
                        ),
                    )
            except Exception:
                if not runtime_error_propagating:
                    raise
                logger.exception(
                    "VerificationRun finalization failed for URL claim %s; "
                    "preserving the original runtime exception",
                    claim_id,
                )


def _save_claim(claim_id, verdict, source_type, context_text, source_urls=None, *,
                related_proposition=None, related_candidate=None):
    """Save AI analysis output to the Claim record without setting final moderator verdict."""
    from .claim_matching import compute_fingerprint

    latest_run = VerificationRun.objects.filter(claim_id=claim_id).only(
        "status",
        "cancel_requested_at",
    ).first()
    if latest_run is not None and (
        latest_run.status == VerificationRun.Status.CANCELLED
        or latest_run.cancel_requested_at is not None
    ):
        logger.info(
            "Skipping claim persistence for cancelled verification run %s.",
            latest_run.pk,
        )
        return None

    try:
        if not isinstance(verdict, dict):
            raise TypeError("verdict must be a dictionary")

        if source_urls is None:
            source_urls = []
        elif isinstance(source_urls, str):
            source_urls = [source_urls]

        first = source_urls[0] if source_urls else None
        if isinstance(first, dict):
            top_url = first.get("url", "")
        elif isinstance(first, str):
            top_url = first
        else:
            top_url = verdict.get("source_url") or ""

        ai_verdict_value = verdict.get("verdict")
        if "verdict" in verdict:
            ai_verdict_max_length = Claim._meta.get_field("ai_verdict").max_length
            if ai_verdict_value is not None:
                if not isinstance(ai_verdict_value, str):
                    raise TypeError("verdict value must be a string or None")
                if len(ai_verdict_value) > ai_verdict_max_length:
                    raise ValueError("verdict value exceeds the model field length")

        confidence = verdict.get("confidence_score", 0)
        if isinstance(confidence, bool):
            raise TypeError("confidence score must not be boolean")
        if confidence is None:
            confidence = 0 if ai_verdict_value == "UNVERIFIED" else None
        else:
            if not isinstance(confidence, Number):
                raise TypeError("confidence score must be numeric")
            try:
                normalized_confidence = float(confidence)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("confidence score cannot be stored") from exc
            if not math.isfinite(normalized_confidence):
                raise ValueError("confidence score must be finite")
            if normalized_confidence < 0 or normalized_confidence > 100:
                raise ValueError("confidence score must be between 0 and 100")
            confidence = normalized_confidence

        score_context = verdict.get("score_context")
        if confidence is not None and ai_verdict_value == "UNVERIFIED":
            confidence = min(confidence, 49.0)
            score_context = (
                "Evidence remains insufficient for a decisive verdict; "
                f"final confidence is {confidence:g}%."
            )
        elif confidence is not None and ai_verdict_value in {
            "FACT", "FAKE", "MISLEADING", "SATIRE",
        } and confidence > 99.0:
            confidence = 99.0
            score_context = (
                "Automated verdicts never represent absolute certainty; "
                "final confidence is 99%."
            )

        # Replace or clear the private trace atomically with the primary result.
        confidence_breakdown = finalize_result_trace(
            verdict, expected_score=confidence, expected_verdict=ai_verdict_value,
        )

        if score_context is not None:
            score_context = str(score_context)
            score_context_max_length = Claim._meta.get_field("score_context").max_length
            original_score_context_length = len(score_context)
            if original_score_context_length > score_context_max_length:
                logger.warning(
                    "Truncating score_context for claim %s from %s to %s characters.",
                    claim_id,
                    original_score_context_length,
                    score_context_max_length,
                )
                score_context = score_context[:score_context_max_length]

        claim = Claim.objects.get(id=claim_id)
        claim.ai_verdict = ai_verdict_value
        # Keep final_verdict reserved for the authoritative adjudication service.
        claim.ai_summary = verdict.get("summary")
        claim.ai_reasoning = verdict.get("reasoning")
        claim.score_context = score_context
        claim.consensus_score = confidence
        claim.confidence_breakdown = confidence_breakdown
        claim.source_type = source_type
        claim.context_text = context_text
        # A new primary analysis invalidates all earlier optional bindings.
        if claim.claim_type in {Claim.ClaimType.IMAGE, Claim.ClaimType.URL}:
            claim.relatedness_context = {}
            claim.relatedness_decision = None
        claim.source_link = top_url or None
        claim.top_verdict_source = top_url or None
        claim.ai_sources = source_urls
        claim.verified_via = Claim.VerificationSource.AI_EXTENSION

        # Compute fingerprint if not already set (e.g., text claims where
        # context_text is only available after OCR/extraction)
        if not claim.claim_fingerprint:
            if claim.claim_type == "IMAGE" and claim.media_hash:
                claim.claim_fingerprint = compute_fingerprint("IMAGE", claim.media_hash)
            elif claim.claim_type == "URL" and claim.url_link:
                claim.claim_fingerprint = compute_fingerprint("URL", claim.url_link)
            elif context_text:
                claim.claim_fingerprint = compute_fingerprint("TEXT", context_text)

        # Compute semantic embedding only when the field is truly unset.
        # pgvector may deserialize an existing vector as an array, whose
        # boolean truth value is intentionally ambiguous.
        if context_text and claim.claim_embedding is None:
            from .embedding_service import generate_embedding

            try:
                embedding = generate_embedding(context_text)
                if embedding:
                    claim.claim_embedding = embedding
            except Exception:
                logger.warning(
                    "Failed to generate embedding during _save_claim for claim %s.",
                    claim_id,
                )

        claim.save(
            update_fields=[
                "ai_verdict",
                "ai_summary",
                "ai_reasoning",
                "score_context",
                "consensus_score",
                "confidence_breakdown",
                "source_type",
                "context_text",
                "source_link",
                "top_verdict_source",
                "ai_sources",
                "verified_via",
                "claim_fingerprint",
                "claim_embedding",
                "last_updated",
                "relatedness_context",
                "relatedness_decision",
            ]
        )
        logger.info(
            "Claim %s AI analysis saved — ai_verdict: %s, fingerprint: %s",
            claim_id,
            claim.ai_verdict,
            claim.claim_fingerprint,
        )
        # Optional relatedness remains post-save, but subject classification
        # was already queued from durable normalized claim text before evidence
        # retrieval/final reasoning.
        if (related_proposition is not None
                and claim.claim_type in {Claim.ClaimType.IMAGE, Claim.ClaimType.URL}):
            _record_related_published_claim(claim, related_proposition, related_candidate)
        return claim
    except ClaimPersistenceError:
        raise
    except Exception as exc:
        logger.error("Claim persistence failed for claim %s.", claim_id)
        raise ClaimPersistenceError(
            f"Claim persistence failed for claim {claim_id}."
        ) from exc


@shared_task(soft_time_limit=30, time_limit=35, max_retries=0)
def validate_related_fact_check(decision_id):
    """Optional one-shot classifier; never changes the primary AI result."""
    from .verification.relatedness import process_decision
    process_decision(decision_id)


@shared_task(soft_time_limit=25, time_limit=30, max_retries=0)
def build_evidence_url_preview(evidence_id, expected_url):
    """Populate bounded URL metadata without delaying evidence submission."""
    evidence = EvidenceSubmission.objects.filter(
        pk=evidence_id,
        evidence_url=expected_url,
    ).first()
    if evidence is None:
        return False

    now = timezone.now()
    if evidence.url_safety_status == EvidenceSubmission.UrlSafetyStatus.KNOWN_THREAT:
        EvidenceSubmission.objects.filter(
            pk=evidence_id,
            evidence_url=expected_url,
        ).update(
            url_preview_status=EvidenceSubmission.UrlPreviewStatus.BLOCKED,
            url_preview_checked_at=now,
            url_preview_failure_reason="KNOWN_THREAT",
        )
        return False

    try:
        metadata = fetch_url_preview_metadata(expected_url)
    except UrlPreviewFetchError as exc:
        security_block_codes = {
            "INVALID_URL",
            "INVALID_HOSTNAME",
            "INVALID_PORT",
            "UNSUPPORTED_PORT",
            "DNS_INVALID_ADDRESS",
            "DNS_UNAVAILABLE",
            "NON_PUBLIC_ADDRESS",
            "TOO_MANY_REDIRECTS",
        }
        preview_status = (
            EvidenceSubmission.UrlPreviewStatus.BLOCKED
            if exc.code in security_block_codes
            else EvidenceSubmission.UrlPreviewStatus.UNAVAILABLE
        )
        EvidenceSubmission.objects.filter(
            pk=evidence_id,
            evidence_url=expected_url,
        ).update(
            url_preview_status=preview_status,
            url_preview_title="",
            url_preview_description="",
            url_preview_site_name="",
            url_preview_final_url=None,
            url_preview_checked_at=now,
            url_preview_failure_reason=exc.code,
        )
        return False
    except Exception:
        logger.exception(
            "Unexpected evidence URL preview failure for evidence_id=%s",
            evidence_id,
        )
        EvidenceSubmission.objects.filter(
            pk=evidence_id,
            evidence_url=expected_url,
        ).update(
            url_preview_status=EvidenceSubmission.UrlPreviewStatus.UNAVAILABLE,
            url_preview_title="",
            url_preview_description="",
            url_preview_site_name="",
            url_preview_final_url=None,
            url_preview_checked_at=now,
            url_preview_failure_reason="INTERNAL_ERROR",
        )
        return False

    updated = EvidenceSubmission.objects.filter(
        pk=evidence_id,
        evidence_url=expected_url,
    ).update(
        url_preview_status=EvidenceSubmission.UrlPreviewStatus.READY,
        url_preview_title=metadata.title,
        url_preview_description=metadata.description,
        url_preview_site_name=metadata.site_name,
        url_preview_final_url=metadata.final_url,
        url_preview_checked_at=now,
        url_preview_failure_reason="",
    )
    return bool(updated)


def dispatch_evidence_url_preview(evidence_id, evidence_url):
    """Best-effort enqueue after commit; preserve evidence if the broker is down."""
    try:
        build_evidence_url_preview.delay(str(evidence_id), evidence_url)
    except Exception:
        logger.exception(
            "Could not queue evidence URL preview for evidence_id=%s",
            evidence_id,
        )
        EvidenceSubmission.objects.filter(
            pk=evidence_id,
            evidence_url=evidence_url,
        ).update(
            url_preview_status=EvidenceSubmission.UrlPreviewStatus.UNAVAILABLE,
            url_preview_checked_at=timezone.now(),
            url_preview_failure_reason="QUEUE_UNAVAILABLE",
        )


@shared_task
def update_contributor_trust_score(contributor_id, evidence_status=None):
    """Backward-compatible task entrypoint; now recalculates trust from the full formula."""
    try:
        recompute_user_trust_score(contributor_id)
    except User.DoesNotExist:
        return


@shared_task
def recompute_user_trust_score_task(user_id):
    try:
        recompute_user_trust_score(user_id)
    except User.DoesNotExist:
        return


@shared_task
def index_official_fact_check_task(
    fact_check_id,
):
    """
    Generate/update search indexes for a
    published OfficialFactCheck.
    """

    from .knowledge_reuse_service import (
        index_published_fact_check,
    )

    try:
        fact_check = OfficialFactCheck.objects.get(id=fact_check_id)

    except OfficialFactCheck.DoesNotExist:
        logger.warning(
            "OfficialFactCheck %s not found " "during indexing.",
            fact_check_id,
        )

        return False

    try:
        return index_published_fact_check(fact_check)

    except Exception as error:
        logger.exception(
            "Failed to index " "OfficialFactCheck %s: %s",
            fact_check_id,
            error,
        )

        return False
