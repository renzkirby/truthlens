# Partner publishing checkpoint 2 — media and management

Checkpoint 1 passed 8 foundation tests and 156 combined SQLite tests locally.
Checkpoint 2 adds private media and internal published-content management.
No public routes, UI or moderation changes are enabled.

## Storage requirements (before integration tests)
- Provision a **private** Supabase bucket named `organization-post-images` (or explicit Django setting `SUPABASE_ORGANIZATION_POST_IMAGES_BUCKET`).
- Only server service credentials may read/write the bucket. Do not grant anon/authenticated direct object access.
- No signed or public URLs; the future API must serve validated image bytes with Cache-Control: private, no-store and X-Content-Type-Options: nosniff. Public post reads must recheck publication and organization eligibility. Draft reads use active scoped membership.
- Upload cap 5 MiB, JPEG/PNG/WebP, no animation, source dimension cap 4096, normalized PNG max dimension 1600 and output cap 8 MiB. Alt text and image rights confirmation required, credit optional.
- Each image has a generated immutable key. Replacement/removal cleans old objects after commit; errors leave only private orphan objects. Periodic reconciliation/cleanup and real storage policy verification remain release gates. Never change this bucket to public.
- The service currently performs storage upload within a bounded database transaction. Review latency and lock order before public enablement; no outer application-owned atomic block around replacement.

## Management
- Shared drafts remain editable by all four authorized roles.
- After publication the actual publisher (not merely the draft creator) and current admins can edit or withdraw.
- Edits preserve the publication timestamp and actual publisher, increment revision, record edit time and reconfirm republication rights.
- Withdrawal retains content and media for authorized moderation history. It does not alter Safety removal metadata.
- Ordinary publication edits and image replacement/removal reject Safety-removed content. Active-case guards, immutable audit events, authorized historical media access, notification and reconsideration are still required before public API activation.
- Restricted users may withdraw eligible content without bypassing institutional permissions.

## Test status
Checkpoint 2 tests are authored, not executed in the connector-only environment. Run the two organization post modules and broader regressions in local settings_test. SQLite does not validate PostgreSQL locking or migrations. Do not merge until governance, API, frontend and release gates are complete.
