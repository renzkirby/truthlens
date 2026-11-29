# Legal policy foundations — release plan

Status: automatic public draft review interfaces in development, staging and production. Baseline c239e2c6. The implementation and coordinated deployment instructions are described in LEGAL_POLICY_PREVIEW.md; formal adoption and effective contractual acceptance remain separate. Contact supplied by project team: truthlens.dev@gmail.com. Mailbox ownership/monitoring and responsible operator are not independently verified.

## Approved presentation

- Terms of Use and Privacy Policy as separate documents, linked to existing Community and Partner Guidelines, consistent with existing documentation layout.
- Version and effective date at the bottom of each document, historical versions accessible when they exist.
- No version number on review screens. Present clear links to exact document digests. Record draft acknowledgment separately for each document; neither constitutes effective contractual acceptance or blanket consent. Adopted Terms agreement and privacy notice acknowledgment will be separate future actions.
- One shared contact mailbox. No invented company, DPO, or university responsibility. No dedicated privacy dashboard or CMS.
- Formal organizational expansion can be deferred, not legal duties applicable to current processing.

## Release blockers (not future-only recommendations)

1. Confirm actual controller(s), authorized contact address, DPO designation or coverage, and applicable NPC registration and assessment duties. Confirm mailbox is monitored, define responsible staff and a rights request/breach procedure. Do not name university as operator without authorization.
2. Verify deployed AI/provider terms, billing and fallback routing, data use/retention, hosting locations, agreements and audience eligibility. Gemini terms restrict unpaid personal/confidential/sensitive data and under-18 audience access. Warnings and an age checkbox alone are not compliance. Disable or restrict unsuitable processing routes; do not rely on consent to override provider terms.
3. Establish private verification history and object-level authorization, including guest retrieval. Current baseline: api/views.py public_user_claims exposes check history to authenticated users; ClaimViewSet returns claimable records; get_claim_analysis is AllowAny by ID; snippet upload generates public storage URLs through api/services.py. Audit polling, match/cache, serializers, guest sync, professional intake, exports, admin access and legacy storage before changing access. UUID secrecy is not authorization. Separate personal history from safely reusable knowledge and deliberately shared material.
4. Confirm Supabase bucket permissions, migration of existing public verification media, signed/authorized access, cache behavior, cleanup and rollback. Do not break public avatars/logos or professional publication snapshots. Prevent exposure of private media through evidence links.
5. Confirm extension-specific processing, disclosures before installation/collection as applicable, store listing and developer declarations, narrow permissions, third-party use and human access. Obtain specific permission for review of selected extension-derived material when required; audit automatic intake and guest history association. Guest history import must be a deliberate choice. Anonymization does not by itself eliminate Chrome Limited Use restrictions.
6. Approve and implement justified retention and disposal schedules, lawful basis assessments including sensitive data, privacy impact assessment, provider inventory, research protocol and minimum workable request process. Do not publish promises of export, deletion, privacy or retention not actually supported.

## Implementation sequence

A. Draft documentation and review: production routes, draft-only acknowledgment records and review UI. No formal adoption, blanket consent or provider/storage modifications.

B. Technical privacy foundations: design and test private access and sharing, guest capability/authorization lifecycle, storage separation and legacy migration, guest import and provider eligibility. Scope and approve separately before production changes. Preserve existing adjudication, published knowledge, governance and history integrity. If privacy cannot be established, use synthetic/public non-personal test material only in a restricted development/demo environment and do not assume that draft documents cure existing live exposure.

C. Legal integration after foundations: immutable backend registry with canonical versions and digest, draft versus effective status, publicly readable drafts distinguished from adopted legal text, registration and Google signup, existing account and invitation paths, guest/extension notices and specific consent as required. Backend authoritative acceptance; stale version rejection; transactional append-only records for actual actions; no backfill of fictitious acceptance. Preserve sign-out, policy viewing, account recovery and privacy requests regardless of acceptance. Mandatory effective contractual acceptance remains inactive until formal adoption. Use accessible layout, metadata footer, and simple acceptance screen without version labels. Changes affecting privacy require their own notice/consent analysis rather than forced acceptance of all processing.

D. Account lifecycle and privacy rights: approved export/deletion/closure, de-identification and retention mechanisms; no cascade deletion of legitimate published knowledge without assessment. Manual rights procedure already required before activation.

E. Stabilization: targeted and combined automated tests, actual database/storage/provider configuration review, web/extension integration checks, manual QA, independent institutional/legal/privacy review and final release authorization.

## Required validation

Test ownership and cross-user/guest access across every claim path; cache reuse without personal disclosure; publication and professional workflows; migration/rollback and signed URL expiry; guest import decline; every signup and invitation path; direct API and old extension bypass; stale version and repeated/concurrent acceptance; authentication/recovery; privacy requests with declined terms or restricted account; accessibility, mobile and themes; backend and frontend regression suites, production builds, deployment checks and Chrome disclosures. No production data used for test fixtures without appropriate authorization.

## Primary references (reviewed 2026-11-29)

- RA 10173, sections 11–13, 16, 20–21: https://privacy.gov.ph/data-privacy-act/
- NPC implementing rules: https://privacy.gov.ph/implementing-rules-regulations-data-privacy-act-%202012/
- NPC DPO designation: https://privacy.gov.ph/appointing-a-data-protection-officer/
- Chrome Web Store Program Policies: https://developer.chrome.com/docs/webstore/program-policies/policies
- Gemini API Additional Terms: https://ai.google.dev/gemini-api/terms

This plan is engineering preparation, not legal certification. Reconfirm current requirements and production facts before adoption.
