# Legal document preview — developer instructions

This implementation is a **local development preview only**, not publication or adoption of legal terms. It does not resolve existing claim visibility, storage, provider, controller, DPO, data retention or other release blockers in LEGAL_POLICY_RELEASE_PLAN.md.

## Scope

- Public-in-development Terms of Use and Privacy Policy pages with the version/effective date at the bottom and related policy navigation.
- Password registration requires both exact document digests and an explicit checkbox in preview mode. Records are written transactionally with the user account.
- Google registration presents the same checkbox, records the action after successful Google authentication, and falls back to the agreement gate on failure. Google sign-in and invitation-created accounts meet the website preview gate when entering authenticated routes. No new Google account-creation interception or global API middleware is introduced.
- Existing account agreement gate records separate Terms agreement and privacy notice acknowledgment. The modal shows no versions and supports sign-out and privacy contact.
- Draft policy links in the footer, login, account menu, Settings, Management Console, and development extension popup.
- Acceptance records are test-only and cannot be interpreted as legal acceptance of future effective documents. A changed digest requires fresh preview agreement.
- Canonical preview content: backend/truthlens_backend/api/legal_policy_documents.json. Earlier Markdown drafts remain working references. Neither constitutes an adopted policy.
- No new claim access rules, provider calls, verification pipeline changes, storage changes, or age enforcement.

## Local preview

Use a development database and synthetic test accounts only. Do not use a production database or real user data.

No legal-policy environment flags are required. The backend preview is automatically available under the existing development environment (APP_ENV=development and DEBUG=True). Apply migration 0117 after checking the target database, then start the usual Django server.

Website: start the usual Vite development server. A production Vite build cannot activate this preview. Use the matching development backend, not a deployed API.

Extension: use the existing development build mode and local web and API base URLs. The preview links and informational notice are not an extension consent or API authorization mechanism. Production extension builds remain unchanged.

The backend preview is unavailable outside development/debug mode, including test, staging and production. Preview records remain separate. No real acceptance is inferred.

## Validation

Run Django check, migration consistency, auth and relevant community/workspace tests, frontend unit tests, lint, and web/extension production builds. For a reused SQLite test database, rebuild once if the new test table is missing (do not delete or reset a development or production database).

Manual preview checks: public pages without login; metadata at bottom; active table-of-contents highlight on click, scroll and Back/Forward (including final sections); registration agreement spacing; exact review links; no prechecked agreement; email and Google registration; existing account modal, sign-out and reload; separate accounts; stale document and offline error paths; invitation and recovery routes; mobile and dark mode; extension links; non-development environments retain previous behavior. Review the production build separately to confirm preview routes and links remain inactive.

## Not ready for public activation

Before final adoption, remove the development-preview labels from registration, the modal and the legal pages only when the documents are approved and effective. If merging the inactive draft preview before adoption, retain a visible draft indicator so preview agreement is not mistaken for an effective contract. The document pages show draft status and the not-yet-adopted effective date in their footer, rather than a prominent heading notice. The registration and agreement screens retain the preview notice until adoption.

The website preview gate is a UI flow, not global API authorization. Google login and invitation APIs can create accounts before the gate, and existing extension/API clients are unaffected. Active contractual enforcement, extension-specific informed consent, immutable published version retention, formal privacy governance, and accurate approved texts require separate release review. Do not treat development records as live agreements or publish draft compliance promises.
