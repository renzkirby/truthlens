# Partner publishing checkpoint 3B — shared Safety core

Checkpoint 3A passed 22 focused tests and 203 combined local SQLite tests.
This checkpoint introduces two compact internal target codes, PARTNER_POST and
PARTNER_COMMENT, within the existing 16-character target fields. It uses the
existing CommunityReport, CommunityReportOutcome, ModerationCase,
CommunitySafetyDecision, reconsideration and Trust Score infrastructure.

- Explicit publication and comment FKs; old discussion target shapes preserved.
- Institutional decisions have organization ownership and no individual owner;
  personal comment decisions retain individual ownership.
- Active case/report deduplication and target-specific mutation guards.
- Internal institutional reports are allowed but affiliation/publishing
  responsibility at intake excludes personal reputation credit without changing
  the authoritative CONFIRMED outcome.
- Shared remove/dismiss/reconsideration path; independent withdrawal and public
  eligibility are not reversed. New restoration checks exact removal timestamp.
- Current active institutional admins can represent their organization; no
  automatic personal enforcement or penalty for an institutional removal.

No public reporting route or UI is enabled. Do not create real partner cases
manually in the development/production DB yet. Queue/detail serializers,
institutional durable notice recipients and fallback delivery, moderator
preview media, historical actor audit, policy 1.3, user-facing links, and
end-to-end regression/actual PostgreSQL migration checks are required before
release. In particular, the current notification pipeline does not yet
deliver institutional notices to administrators. Ensure old report and
moderation APIs do not expose new raw records when enabling the feature.
Tests authored but not executed here.
