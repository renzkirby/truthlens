"""Optional, task-local confidence instrumentation.

The sidecar deliberately uses object identity rather than result-dictionary keys:
provider JSON cannot create a trusted trace and existing result contracts do not
change. Strong references prevent id reuse; the bounded registry is discarded
at task exit, including exceptions. Every optional metadata operation fails
closed without influencing the primary decision.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, replace
import logging

from .confidence_trace import BASIS_KINDS, ConfidenceFactors, start_trace
from .confidence_attribution import capture_attribution

logger = logging.getLogger(__name__)
_MAX_RESULTS = 128
_capture = ContextVar("confidence_capture", default=None)


@contextmanager
def confidence_capture_scope():
    token = _capture.set({})
    try:
        yield
    finally:
        _capture.reset(token)


def _put(result, trace):
    registry = _capture.get()
    if registry is None:
        return
    if len(registry) >= _MAX_RESULTS and id(result) not in registry:
        # Eviction may suppress an explanation, never attach another result's.
        registry.pop(next(iter(registry)))
    registry[id(result)] = (result, trace)


def _drop(result):
    registry = _capture.get()
    if registry is not None:
        registry.pop(id(result), None)


def get_result_trace(result):
    registry = _capture.get()
    if registry is None:
        return None
    entry = registry.get(id(result))
    if entry is None or entry[0] is not result:
        return None
    trace = entry[1]
    if (result.get("verdict") != trace.final_verdict
            or result.get("confidence_score") != trace.final_score):
        return None
    return trace


def capture_origin(result, origin, reason, *, scope="FACTUAL_VERDICT"):
    """Capture only at the trusted boundary that actually selected the score."""
    if _capture.get() is not None:
        try:
            _drop(result)
            _put(result, start_trace(
                scope=scope, origin=origin, origin_reason=reason,
                verdict=result.get("verdict"), score=result.get("confidence_score"),
            ))
        except Exception:
            logger.debug("Confidence origin unavailable", exc_info=True)
    return result


def _transform(previous, result, transform):
    if _capture.get() is None:
        return result
    try:
        trace = get_result_trace(previous)
        if trace is None:
            _drop(result)
            return result
        trace = transform(trace)
        if (trace.final_score != result.get("confidence_score")
                or trace.final_verdict != result.get("verdict")):
            raise ValueError("Confidence trace does not match observed decision")
        _put(result, trace)
    except Exception:
        _drop(result)
        logger.debug("Confidence decision trace unavailable", exc_info=True)
    return result


def carry_trace(previous, result):
    """A metadata-only copy must preserve both score and verdict."""
    return _transform(previous, result, lambda trace: trace)


def _cap(trace, code, limit):
    return trace.record(
        code=code, kind="CAP", status="APPLIED", limit=limit,
        after_score=min(trace.final_score, limit), after_verdict=trace.final_verdict,
    )


def capture_prepolicy_cap(previous, result, *, normalized, code, limit):
    def transform(trace):
        # The original legacy normalization is deliberately left intact.
        if normalized != trace.final_score:
            trace = trace.record(
                code="NORMALIZE_FRACTIONAL_SCORE", kind="SET", status="NORMALIZED",
                after_score=normalized, after_verdict=trace.final_verdict,
            )
        return _cap(trace, code, limit)
    return _transform(previous, result, transform)


def capture_calibration(previous, result, *, caps, qualities=None,
                        conflict_level=None, contextual=False, basis_complete=None,
                        contributors=None, conflicts=None):
    """Use the existing policy's selected qualities and actual applied limits."""
    def transform(trace):
        if qualities is not None:
            verdict = trace.final_verdict
            count = len(qualities)
            kind = previous.get("contextual_basis_kind") if contextual else None
            if type(kind) is not str or kind not in BASIS_KINDS.get(verdict, ()):
                kind = None
            factors = ConfidenceFactors(
                evidence_basis="CONTEXTUAL" if contextual else "VERDICT_ALIGNED",
                evaluated_verdict=verdict,
                contributing_source_count=count,
                average_quality=sum(qualities) / count if count else None,
                conflict_level=None if contextual else (conflict_level or "NONE").upper(),
                contextual_basis_kind=kind,
                contextual_basis_status=(
                    ("VALID" if basis_complete else "INCOMPLETE")
                    if contextual else "NOT_APPLICABLE"
                ),
            )
            trace = trace.with_factors(factors)
            # Attribution is optional even when the aggregate trace is valid.
            attribution = capture_attribution(contributors, conflicts, asdict(factors))
            if attribution is not None:
                trace = replace(trace, attribution=attribution)
        for code, limit in caps:
            trace = _cap(trace, code, limit)
        return trace
    return _transform(previous, result, transform)


def capture_guard(previous, result, *, code, status, limit=None, kind="GUARD"):
    return _transform(previous, result, lambda trace: trace.record(
        code=code, kind=kind, status=status, limit=limit,
        after_score=result.get("confidence_score"), after_verdict=result.get("verdict"),
    ))


def finalize_result_trace(result, *, expected_score, expected_verdict):
    """Validate the selected trace against the existing final save-time values.

    Phase 2C will persist this return value atomically with the primary result.
    No extra query or persistence is performed here.
    """
    try:
        trace = get_result_trace(result)
        if trace is None or trace.final_verdict != expected_verdict:
            return None
        if expected_verdict == "UNVERIFIED":
            trace = _cap(trace, "PERSISTENCE_UNVERIFIED_LIMIT", 49)
        elif trace.final_score > 99:
            trace = _cap(trace, "PERSISTENCE_AI_LIMIT", 99)
        return trace.snapshot(expected_score=expected_score,
                              expected_verdict=expected_verdict)
    except Exception:
        logger.debug("Final confidence trace unavailable", exc_info=True)
        return None
