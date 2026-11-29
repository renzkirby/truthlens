# Legal document review — deployment instructions

The Terms of Use and Privacy Policy draft pages and account review flow are automatically available in development, staging and production. This publishes draft documents for acknowledgment, **not adoption of legally effective terms or consent to processing**. No additional environment variables or manual feature activation are required.

## Scope

- Public draft pages with version, draft status and effective-date metadata at the bottom, active section navigation, and related documents.
- Password registration requires explicit acknowledgment of both exact document digests. Records are written atomically with the account. Google registration presents the checkbox, records acknowledgment after authentication, and falls back to the account review gate on failure.
- Existing accounts receive the review modal on protected website entry unless they already acknowledged the current drafts. Sign-out, public policy pages and privacy contact remain accessible.
- Separate acknowledgment records for the two documents remain in LegalPolicyPreviewAcceptance. The draft status/action is included in the digest; earlier preview records do not count as acknowledgment of the new bundle. Neither earlier nor current records count as acceptance of future adopted Terms.
- Legal links are included in website and extension production builds. The extension notice is informational, not specific consent or an API authorization mechanism.
- Canonical displayed draft content: backend/truthlens_backend/api/legal_policy_documents.json. No verification, provider, storage, governance or age-enforcement changes.

## Deploy

1. Confirm the correct database/environment using existing environment separation controls. Apply migration 0117 with the normal Django migration command before starting the updated API; no new migration is introduced by the automatic rollout change.
2. Coordinate backend and website deployment in the same release window. Old registration clients do not send the required draft acknowledgment; the new website depends on the new endpoints. Do not leave mixed versions running indefinitely. Use a maintenance window if the deployment platform cannot switch them together.
3. Deploy the matching frontend production build and restart backend services as normally required. Extension links appear when the matching extension build is distributed; website deployment does not update installed extension packages by itself.
4. Smoke-test public document routes and authenticated draft review against the deployed API with a dedicated authorized test account; verify email/Google registration and existing accounts. Ensure the mailbox is monitored.
5. If rollback is necessary, roll back website and backend together; leave the additive acknowledgment table intact. Never treat draft records as effective agreement.

The isolated test environment retains normal preexisting registration behavior. Targeted tests select development, staging and production explicitly, including DEBUG=False. Local testing requires only the normal Django server and Vite dev server.

## Outstanding requirements

This rollout does not establish legal compliance or cure existing data handling concerns. Draft labels remain in the account review UI and metadata. The documents contain current limitations and no effective date. The checkbox acknowledges drafts only. Actual Terms adoption, lawful processing assessment, controller/DPO arrangements, approved retention, provider eligibility, extension-specific informed consent, privacy rights procedures and verification/media access boundaries still need resolution under LEGAL_POLICY_RELEASE_PLAN.md. Formal adoption requires new effective documents and separate actual acceptance records. Do not use the review gate as global API authorization; Google/invitation account creation and existing API/extension clients are not globally intercepted.

## Validation

Run Django checks and migration consistency, targeted legal tests and auth regression tests, frontend unit tests and lint, website and extension production builds, and staging smoke tests. Verify draft pages are publicly available, registration/Google review, acknowledgment persistence, sign-out, error recovery, and updated extension links. Actual provider and storage configurations are outside this change.
