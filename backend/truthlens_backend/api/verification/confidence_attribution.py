"""Bounded private attribution for the evidence actually selected by calibration.

The strongest qualifying item in each identity represents that identity's
quality. Ties keep the first item in dossier order. No identities are inferred
from URLs or publisher names. Missing metadata never changes the calculation.
"""
from dataclasses import asdict, dataclass
import math
from urllib.parse import urlsplit
from uuid import UUID

MAX_ATTRIBUTION_ROWS = 256
IDENTITY_KINDS = {"CANONICAL_SOURCE", "EVIDENCE_SOURCE"}


@dataclass(frozen=True, slots=True)
class EvidenceAttribution:
    identity_kind: str
    identity_id: str
    evidence_link_id: str
    evidence_source_id: str
    role: str
    stance: str
    quality: float
    url: str | None


def safe_source_url(value):
    if not isinstance(value, str):
        return None
    url = value.strip()
    if len(url) > 2000 or any(ord(ch) < 32 or ord(ch) == 127 for ch in url):
        return None
    try:
        parts = urlsplit(url)
        if (parts.scheme.lower() not in ("http", "https") or not parts.hostname
                or parts.username is not None or parts.password is not None):
            return None
        return url
    except ValueError:
        return None


def _uuid(value):
    if type(value) is not str or str(UUID(value)) != value:
        raise ValueError("Invalid attribution identity")
    return value


def capture_attribution(contributors, conflicts, factors):
    """Build the optional attribution from the actual selected item references."""
    if contributors is None or conflicts is None:
        return None
    try:
        if len(contributors) + len(conflicts) > MAX_ATTRIBUTION_ROWS:
            return None
        rows = []
        for role, selections in (("CONTRIBUTING", contributors), ("CONFLICTING", conflicts)):
            for group, item, quality in selections:
                rows.append(EvidenceAttribution(
                    identity_kind=group.identity_kind,
                    identity_id=str(group.identity_id),
                    evidence_link_id=str(item.evidence_link_id),
                    evidence_source_id=str(item.evidence_source_id),
                    role=role, stance=str(item.stance), quality=quality,
                    url=safe_source_url(item.url) or safe_source_url(item.canonical_url),
                ))
        validate_attribution([asdict(row) for row in rows], factors)
        return tuple(rows)
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def validate_attribution(raw, factors):
    """Validate exact shape, identity uniqueness, stance, count and metrics."""
    def require(condition):
        if not condition:
            raise ValueError("Invalid confidence attribution")

    require(type(raw) is list and len(raw) <= MAX_ATTRIBUTION_ROWS)
    basis = factors["evidence_basis"]
    require(basis in {"VERDICT_ALIGNED", "CONTEXTUAL"})
    verdict = factors["evaluated_verdict"]
    count = factors["contributing_source_count"]
    rows, qualities, conflicts = [], [], []
    identities, links = set(), set()
    for row in raw:
        require(type(row) is dict and row.keys() == EvidenceAttribution.__dataclass_fields__.keys())
        kind, identity = row["identity_kind"], _uuid(row["identity_id"])
        source_id, link_id = _uuid(row["evidence_source_id"]), _uuid(row["evidence_link_id"])
        require(type(kind) is str and kind in IDENTITY_KINDS)
        require(kind != "EVIDENCE_SOURCE" or identity == source_id)
        role = row["role"]
        require(type(role) is str and role in {"CONTRIBUTING", "CONFLICTING"})
        key = (kind, identity, role)
        require(key not in identities and link_id not in links)
        identities.add(key)
        links.add(link_id)
        quality = row["quality"]
        require(type(quality) in (int, float) and 0.50 <= quality <= 1 and math.isfinite(quality))
        stance = row["stance"]
        require(type(stance) is str)
        url = row["url"]
        require(url is None or (type(url) is str and safe_source_url(url) == url))
        if role == "CONTRIBUTING":
            require(stance in (
                {"SUPPORTS", "REFUTES", "CONTEXT"} if basis == "CONTEXTUAL"
                else {"SUPPORTS"} if verdict == "FACT" else {"REFUTES"}
            ))
            qualities.append(float(quality))
        else:
            require(basis == "VERDICT_ALIGNED" and quality >= 0.60)
            require(stance == ("REFUTES" if verdict == "FACT" else "SUPPORTS"))
            conflicts.append(float(quality))
        rows.append({**row, "quality": float(quality)})

    require(len(qualities) == count)
    require((sum(qualities) / len(qualities) if qualities else None) == factors["average_quality"])
    if basis == "VERDICT_ALIGNED":
        level = "STRONG" if any(q >= 0.80 for q in conflicts) else "MODERATE" if conflicts else "NONE"
        require(level == factors["conflict_level"])
    return rows
