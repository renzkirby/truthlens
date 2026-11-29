# Partner community publishing — implementation checkpoint 1

Baseline: 12539e3839eab38e6a313e356c37bc65a5a3d216. This is a private backend foundation, NOT a release.

## Implemented
- Separate OrganizationPost model and additive migration; nullable published_at denotes a draft.
- All four current active verified Partner roles have institutional publishing authority; admin has separate management capability. No changes to professional fact-check publishing authority or workspace capability projection.
- Shared draft creation/editing, revision conflict detection, creator/admin draft deletion, server-controlled actor attribution and validated publication transition.
- Public eligibility query excludes drafts, withdrawn posts, removed posts and ineligible organizations. No public route calls it yet.
- Reuse of versioned discussion/publication rich text; title and republication validation when publishing. No scraping.

## Release gates (not implemented in checkpoint 1)
- Private image storage: existing logo storage returns public URLs. Use private storage and authorization-checked media delivery for drafts and hidden content, no durable public object URLs; test replacement, cleanup, byte/dimension/type limits, cache behavior and alt text. No uploads yet.
- Complete comments and typed Safety target FKs, mutually exclusive target constraints, case/report dedupe, immutable institutional decision snapshots and notice recipients. Do not assign organizational ownership to an individual for Trust Score or account enforcement. Reconsideration must not override withdrawal or public eligibility.
- Admin vs original publisher published-content management, audit event design, safe withdrawal during case review, personal restriction rules. Resolve lock order with Safety and governance paths before enabling public writes.
- API permissions, explicit draft management (including private profile access), safe public routes, pagination, filters, composer and profile UI; no public exposure before Safety is complete.
- Policy version update, notification routing, accessibility walkthrough, PostgreSQL concurrency/migration testing and full regressions.

## Test gate
Run makemigrations --check --dry-run, migrate on a disposable test DB, and targeted tests plus existing workspace, community and governance regressions. No tests or deployment were run in the GitHub-only editing environment. Do not merge or enable the feature from this checkpoint.
