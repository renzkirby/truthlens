# Partner publishing checkpoint 3A — personal comments

Checkpoint 2 passed 15 focused tests and 163 combined SQLite tests locally.

This checkpoint adds a separate OrganizationPostComment model and internal service. It intentionally does not expose new endpoints or accept new Safety targets.

- Individual Community identities (including eligible partner members) can comment on currently visible posts and articles; platform staff identities and contribution-restricted accounts cannot create/edit.
- Only the individual commenter can edit or withdraw their comment. Organizational publishing authority does not authorize editing readers' comments.
- One level of replies in v1: reply to the original comment, no deeply nested trees. Preserve existing replies with a generic unavailable-parent placeholder when a comment is withdrawn or Safety-removed. Do not expose hidden text, rich content, or identity through the public projection.
- Comment identity/context are immutable; cross-post replies rejected. Revision checks prevent silent stale edits. Withdrawal is soft and remains available to a restricted commenter even after the publication becomes hidden.
- No comment likes, verification actions, notification delivery or Trust Score changes in this checkpoint.

## Critical next gate — integrated Safety
The existing CommunityReport, CommunityReportOutcome, ModerationCase and CommunitySafetyDecision target-type fields use max_length=16. The proposed ORGANIZATION_POST and ORGANIZATION_POST_COMMENT codes require an explicit length migration (or shorter, consistently named values).
Existing cases and decisions require thread context. Extend all related models, constraints, immutable snapshots, target-specific services, report intake, queue/detail serializers, reconsideration, Trust Score eligibility and notifications together; do not use fake Thread records. Preserve historical rows and keep existing verification-case behavior unchanged.
Use institutional owner snapshot separate from the publishing actor; no personal penalties or enforcement for institutional content, no self-report reputation rewards. Add active-case mutation guards for post text, images and comments. Ensure restoration never undoes withdrawal or partner visibility restrictions.
Comment APIs and UI must use privacy-safe projections; test removed/withdrawn parent behavior and all relevant authorization paths. No public exposure until governance and storage gates are complete.

Tests authored, not executed in connector environment. Run local test settings and later PostgreSQL migration checks.
