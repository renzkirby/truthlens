# AI Confidence Score Breakdown — Phase 1 design contract

Status: Phase 2C private persistence and public explanation implemented; frontend integration pending (Final Defense Revision 2).
Audit baseline: `5eba3849505ea5ce73ee9951587fff200dd59352`.
This document does not change the running system, scoring rules, prompts, dependencies, or pipeline version.

## Purpose and non-goals

Explain the score actually used by TruthLens, not invent weighted sub-scores. Confidence is an automated assessment of the selected verdict given available evidence, not a calibrated probability that the underlying claim is true, empirical accuracy, an organization trust score, or a source credibility rating. Preserve existing verdict, confidence, retrieval, provider, cache eligibility, official authority and cancellation behavior. No additional model calls, evidence retrieval, or inference on reads. No retroactive fabrication; existing results without a recorded trace continue to work.

## Audited decision paths

| Path | Current behavior | Required explanation |
| --- | --- | --- |
| Persisted-evidence GFC and live-web evaluation (TEXT, FILE via shared text pipeline, IMAGE, URL) | Validated evaluator score; possible secondary audit or rule replacement; deterministic ceilings; conditional support gates; final save limits | Trace actual origin, adjustments and evidence metrics used, in order |
| Primary-source recovery | A bounded second attempt can replace the first result | Record the selected result only; do not mix rejected attempt evidence/score with accepted attempt |
| Misleading materiality and FAKE nonconfirmation audit | Audit may supply a replacement normalized score/verdict | Distinguish primary vs secondary evaluator score; capture at validated response boundary |
| Misleading audit fallback / structured misleading shortcut | Existing selected score capped at 85 | Record explicit pre-policy cap, including when nonbinding |
| Persisted satire audit | Fixed 95 when direct provenance is established; otherwise zero/UNVERIFIED as applicable; deterministic qualifying shortcut may retain evaluator score | Label fixed audit-based score vs retained evaluator score accurately |
| FAKE false-context/non-media and structured misleading relationship audits | Qualified outcomes can supply fixed 90; unresolved outcomes can return zero/UNVERIFIED | Label rule-based audit outcome, not numeric model output |
| Text/image satire shortcut | Fixed 99 from article_stance SATIRE | Record configured/source-provenance path; no evidence-group quality claim |
| URL satire shortcut | Fixed 95 | Same, with actual fixed value |
| Image without text, forensic branch | int(ai_prob * 100), MISLEADING; save limit still applies | Separate image-forensic score scope, not factual claim confidence or corroboration |
| Context-limited / no persisted evidence / media retrieval failure / legacy evaluator error | Explicit zero UNVERIFIED or other existing failure lifecycle | Record known reason and actual zero where a result is stored; no invented group metrics |
| run=None legacy evaluators | GFC/Tavily use rendered raw context without persisted-group calibration | Score origin only if reliably captured; evidence factors not assessed by the policy |
| ClaimGate out-of-scope / insufficient context, failed/cancelled/pending run with no result | Lifecycle response, not completed AI score | No breakdown for a non-result; preserve existing response contract |
| Direct cache hit | Existing claim result returned | Retain original stored trace, no new evaluation; indicate reuse only when known |
| Second-chance automated reuse | Copies prior AI verdict, score and sources, not human authority | Copy matching original trace with explicit reused provenance; clear if absent |
| Exact/equivalent published resolution / human adjudication | Institutional authority, independent of automated confidence | No public AI confidence breakdown for authoritative resolution |
| Community thread with AI result | COMMUNITY_THREAD is a presentation route, not a human verdict | Expose eligible AI trace when displayed verdict actually matches AI verdict |

Sources: `api/verification/confidence_policy.py` (calibration and support guards), `api/services.py` (normalization, five evaluator templates and secondary audits), `api/tasks.py` (runtime paths, recovery, cache copying and _save_claim), `api/verification/grouping.py` and `evidence_dossier.py` (identity/assessment scope), `api/claim_matching.py`, `api/views.py`, `api/serializers.py` (public result contract). Paths relative to backend/truthlens_backend unless otherwise noted. Before migration, enumerate other primary-result writers and all API/client adapters; the audit covers the principal verification pipeline, not a proof that no other writers exist.

## Exact current deterministic policy

A qualifying item's quality is min(relevance_score, directness_score), both finite unit scores in [0,1]. A qualifying item has quality >= 0.50. For FACT, SUPPORTS aligns with verdict and REFUTES opposes it; for FAKE this is reversed. CONTEXT and UNKNOWN are not supporting FACT/FAKE evidence. Take the best qualifying aligned item per group. Groups use canonical_source_id when available, otherwise evidence_source_id. A group is not a proven independent publisher, and group counts are not the count of displayed URLs.

Source identity cap: 0 -> 60; 1 -> 90; 2 -> 95; >=3 -> 97. Average the best aligned qualities across qualifying groups; quality cap: no groups -> 60, <0.60 -> 70, [0.60,0.75) -> 85, [0.75,0.90) -> 93, >=0.90 -> 97. Missing average is null, never 0. Opposing group best quality >=0.80 gives strong conflict ceiling 75; otherwise >=0.60 gives moderate ceiling 85; otherwise no conflict ceiling. A source group can contain both aligned and opposing items. For FACT/FAKE: min(input_score,99,identity_cap,quality_cap,applicable_conflict_cap). Retain full precision for calculation; round only presentation.

MISLEADING/SATIRE use validated contextual basis kind and exact evidence-link IDs. All requested IDs must resolve to usable assessed SUPPORTS/REFUTES/CONTEXT items; best basis quality per contributing identity drives the same topology/quality limits. Missing/invalid basis -> min(input_score,99,60); ordinary FACT/FAKE conflict policy does not apply to contextual verdicts. UNVERIFIED -> min(input_score,49); no ordinary source/quality/conflict factors calculated by this branch. Decisive support gate may downgrade FACT/FAKE depending on assessment availability, strict low-quality mode and official-rating exceptions. Noneditable fallback may set UNVERIFIED and zero if assertion or identity-anchor support is missing. _save_claim independently enforces UNVERIFIED <=49 and decisive automated <=99, normalizes null UNVERIFIED to zero, validates numeric range. Do not claim a gate passed if it did not execute. Do not label relevance/directness as independently measured source credibility.

Service score normalization converts strictly fractional values between 0 and 1 to percentages (rounded to six decimals); do not change this compatibility behavior or apply it twice. Numeric values 0 and 1 retain their current meaning.

## Proposed v1 data contract

Nullable `confidence_breakdown` on the current primary Claim AI result, stored atomically with ai_verdict, consensus_score, score_context and other primary result fields. Use a JSONField default null; no historical backfill. Internal capture should use trusted typed helpers and allowlisted reason codes, never model-supplied trace objects. Keep policy version separate from existing pipeline version. Public projection excludes internal run/evidence IDs, prompts, credentials, raw provider messages and private source details. Internal provenance may retain originating run identity where known; never create a misleading link for copied or legacy results. Record reuse separately from score origin; same-claim cache responses may label reuse from the existing cached response envelope. Do not expose claim IDs for second-chance reuse.

Private stored trace shape (illustrative, not historical data; supersedes original public projection proposal):

```json
{
  "schema_version": 1,
  "policy_version": "evidence-ceilings-v1",
  "scope": "FACTUAL_VERDICT",
  "origin": "PRIMARY_EVALUATOR",
  "origin_reason": "PERSISTED_EVIDENCE",
  "reused": false,
  "base_verdict": "FACT",
  "base_score": 96,
  "final_verdict": "FACT",
  "final_score": 93,
  "factors": {
    "evidence_basis": "VERDICT_ALIGNED",
    "evaluated_verdict": "FACT",
    "contributing_source_count": 2,
    "average_quality": 0.83,
    "conflict_level": "NONE",
    "contextual_basis_kind": null,
    "contextual_basis_status": "NOT_APPLICABLE"
  },
  "steps": [
    {"code": "ABSOLUTE_AI_LIMIT", "kind": "CAP", "status": "APPLIED", "limit": 99, "before_score": 96, "after_score": 96, "before_verdict": "FACT", "after_verdict": "FACT"},
    {"code": "SOURCE_IDENTITY_LIMIT", "kind": "CAP", "status": "APPLIED", "limit": 95, "before_score": 96, "after_score": 95, "before_verdict": "FACT", "after_verdict": "FACT"},
    {"code": "EVIDENCE_QUALITY_LIMIT", "kind": "CAP", "status": "APPLIED", "limit": 93, "before_score": 95, "after_score": 93, "before_verdict": "FACT", "after_verdict": "FACT"},
    {"code": "DECISIVE_SUPPORT", "kind": "GUARD", "status": "PASSED", "limit": null, "before_score": 93, "after_score": 93, "before_verdict": "FACT", "after_verdict": "FACT"}
  ]
}
```

- Scope: FACTUAL_VERDICT or IMAGE_FORENSIC. Origin: PRIMARY_EVALUATOR, SECONDARY_EVALUATOR, RULE_ASSIGNED, FORENSIC_MODEL, FALLBACK_ZERO. Base means score origin of the selected decision, not necessarily the earliest provider response. If a later audit replaces an earlier decision, start the selected origin there rather than portraying a new score as an arithmetic deduction from the abandoned score.
- Factors: evidence_basis VERDICT_ALIGNED, CONTEXTUAL, or NOT_ASSESSED; contributing_source_count nonnegative integer or null; average_quality finite [0,1] or null; conflict_level NONE/MODERATE/STRONG or null when not evaluated; contextual_basis_status VALID/INCOMPLETE/NOT_APPLICABLE/NOT_ASSESSED; contextual_basis_kind allowlisted existing contextual kind or null. No assumption of no conflict if not assessed. For forensic/fixed paths without calibration, use null metrics and NOT_ASSESSED.
- Steps: bounded ordered array, allowlisted code and kind (CAP/GUARD/SET), finite scores and verdicts; limit only for cap or applicable guard; before/after chaining and final agreement with primary persisted result. CAP cannot increase score. SET can be used for an explicit recorded replacement, e.g. zero on context-limited downgrade. Guards must distinguish evaluated/passed, downgraded, assessment unavailable, or skipped/exception (separate status/code as appropriate); do not synthesize a pass. Rule origins must have allowlisted reason codes distinguishing text/URL satire, audit-fixed outcomes and fallback reasons. These enumerations are to be finalized as code constants before exposing v1, not arbitrary provider strings.
- Sequential cap display is an explanatory ordering of the existing min operation, not independent weighted deductions. Ties can share the binding ceiling. Nonbinding caps may be shown as limits, never a penalty. The base score can already reflect a validated audit replacement, and upstream 85 caps must be captured before main calibration when applicable.
- All data must be bounded, finite, validated and consistent with actual verdict and confidence. Reject malformed/unknown versions or conflicting snapshots to null rather than changing the verdict or score. Preserve existing score_context and numeric fields. Never parse prose to infer numeric factors or reconstruct old traces from current evidence. No user-provided or LLM-provided arbitrary trace metadata.

## Integration and integrity plan

1. Pure server-generated trace helpers and schema validation with strict keys/types/ranges, bounded step count, origin/basis compatibility, chaining, final score/verdict agreement. Instrument actual decision boundaries in services, confidence_policy and tasks. Prefer explicit internal metadata over trusting arbitrary parsed evaluator dict keys. Preserve existing numeric output and exact score_context semantics, including save-time overwrite, no new provider calls. Test all score/guard paths including normalization, contextual validation, 85 limits, rule replacements and recovery.
2. Add nullable snapshot migration and atomic primary-result write; validate against final save-time score/verdict after all caps. Always clear any previous snapshot on new analysis when new trace is absent/invalid. Reuse original validated trace only with matching score/verdict. Confirm all writers (including bulk updates, cancellation and administrative paths) before release. Preserve authoritative human fields and existing cache policy; do not force re-verification of old claims. No migrations or code in Phase 1.
3. Central public projection in get_match_result, add optional nullable field to ClaimMatchSerializer and completed polling response in views. Preserve pending/failed/cancelled/out-of-scope contract and suppress trace when effective result is published/adjudicated. Test both cache and polling shapes, including COMMUNITY_THREAD with AI and authoritative publication overriding AI. Review alternate serializers and file/snippet endpoints. Avoid extra DB queries on reads. Do not expose private evidence IDs.
4. Verify Page ResultCard/AiConfidence and extension modules/ui.jsx renderer. Review all result adapters, including extension api/background/overlay and popup routes; ensure no dropped field and no duplicate explanations. Expandable disclosure with accessible controls, no additive component bars. Display selected base origin, limits, reason for binding cap, final score and caveat. Separate forensic label. Null/unknown/malformed version -> existing score/context and honest unavailable detail. Treat null as missing (extension currently coerces Number(null) to zero; correct this narrowly during UI work). Escape any text used in extension HTML. Keep old clients compatible.
5. Regression tests: exact parity of old scores/verdicts/summary/score_context; boundary matrix (0/1/2/3+ identities, duplicate sources, quality 0.50/0.60/0.75/0.90, moderate/strong conflict, contextual valid/invalid, missing assessment, lower evaluator score); audit/recovery/caps and final persistence, invalid/stale data, cached/historical data, published/human suppression, API parity, cancellation, frontend null/malformed and mobile/extension rendering. Confirm no extra calls, no extra query count on result reads, and no reliability/latency regression. Use dedicated local test DB for schema changes; all Django tests use --keepdb --settings=truthlens_backend.test_settings. Update release notes and capstone methodology description only to reflect implemented behavior.

Phase 1 acceptance: document reviewed and contract agreed; no runtime changes. Phase 2 begins after approval of this design. Any alteration of confidence methodology itself is out of scope and requires separate evaluation and approval.

## Phase 2A implementation notes

The standalone `api/verification/confidence_trace.py` defines immutable trace, factor and step records, explicit origin_reason and step status codes, strict snapshot validation and detached reuse. evaluated_verdict identifies the verdict to which the recorded metrics belong even if a later guard downgrades it. The allowlisted enums in the module are the v1 contract; future instrumentation may refine them before public exposure. Validation checks observed cap values against recorded metrics and rejects stale/malformed snapshots. It does not perform the actual verification or modify confidence_policy.py. The trace starts with an already-normalized selected score; no second normalization. The future call sites must explicitly catch optional metadata errors and keep primary analysis unaffected. Phase 2B must confirm all enumerated code paths and ensure trace capture is server-owned (not provider JSON). Phase 2A introduces no migration or runtime import. Run the focused tests using the dedicated test settings and --keepdb.

## Phase 2B instrumentation

The selected result dictionary remains unchanged. A bounded task-local ContextVar sidecar retains strong references to actual server-created result objects and immutable traces; copies transfer metadata only at audited boundaries, and scopes reset even after errors. Provider-supplied keys cannot authorize a trace. Each selected evaluation (including recovery) starts an independent trace. The policy records its actual group quality aggregates, contextual basis status, limits and safeguard outcomes; service boundaries distinguish model outputs, secondary audits, fixed-rule scores and explicit zero fallbacks. The existing double fractional normalization on the two upstream 85-cap paths is preserved and recorded if it changes the already-normalized score; this is compatibility documentation, not a methodology change. The final save boundary validates the selected trace against the existing final stored values; it currently discards the return value until Phase 2C adds the nullable snapshot field. No historical data, cache logic, API contract, provider calls or database schema changes in Phase 2B. A missing or malformed trace never blocks ordinary verification. Focused tests exercise actual evaluator paths using mocked providers, cap boundaries, guard outcomes, scope isolation, and output parity. Full end-to-end persistence, cache, cancellation and query-count tests remain Phase 2C/4 work.

## Phase 2C: revised public explanation contract

Approved product direction: expose user-friendly reasons, not evaluator identities, base scores, internal step codes, policy versions, or pipeline details. Migration 0127 adds nullable, non-editable Claim.confidence_breakdown; no data backfill. _save_claim writes or clears this field in the same update as the verdict/score; second-chance reuse copies only a validated matching trace. The principal result writers were identified by searching ai_verdict, consensus_score and score_context and inspecting tasks, views, adjudication, publishing, relatedness and intelligence services. The existing Claim serializers explicitly enumerate fields and do not expose the private trace. The private designation applies to Django API projection; deployment must retain appropriate database/PostgREST access controls.

Public verification responses contain optional `confidence_explanation`, derived deterministically from the validated trace; omitted for missing/invalid historical traces, institutional or human results, and existing non-result lifecycle responses. The payload is {scope: "claim"|"image", criteria: [{key, title, status, description}], limitation: string, caveat: string}. It contains only authored English templates and observed aggregate source counts. No raw trace or provider content. Ordinary factual results use source corroboration, evidence quality (combined relevance/directness), evidence consistency; contextual results use claim context or satire origin instead of ordinary conflict claims. Unverified results explain insufficiency, including when earlier metrics refer to an abandoned verdict. Image forensic results describe image indicators rather than factual certainty. Legacy/no-assessment paths do not fabricate factors. A limiting cap is named only when it equals the final score; otherwise explain remaining automated uncertainty without inventing specific causes. No new LLM requests, external retrieval or database read queries are needed for projection. The existing score_context and numerical score are retained for compatibility. Phase 3 must prefer this explanation and avoid presenting legacy technical context as a duplicate; review client adapters and render safely. The older public raw-trace proposal above is superseded by this section.

## Phase 3A — Verify Page presentation

The Verify Page preserves the public response object for fresh polling and cached matches. Its AI confidence section uses a dedicated component and a native, closed-by-default disclosure titled “Why this confidence score?”. The frontend validates the simplified public shape and applicable verdict/scope, shows only server-authored criteria and limitations, and never uses the private trace. Invalid or missing explanations retain the existing score context; missing scores are not converted into zero. Image analysis has a separate confidence label, and official/human/lifecycle results do not receive the disclosure. Theme tokens, text statuses, responsive wrapping and native keyboard disclosure behavior preserve accessibility. No scoring, backend, extension, or additional dependency changes. Focused node tests cover parsing, eligibility, malformed values, criteria variants and historical fallback; browser layout and keyboard validation remain manual. Phase 3B will apply the same explanation contract to the extension.
