# Publication management shortcuts

- Profile filters and Create post share a wrapping toolbar; Manage posts and drafts stays a secondary link.
- The public card/detail projections are unchanged. Opening options as an eligible member fetches the existing authenticated management detail. Only a matching PUBLISHED response with current revision and explicit can_edit/can_remove flags enables shortcuts. No eager per-card network requests. Failed lookup hides management actions.
- Edit opens the existing management composer via an edit query, with a fresh permission and state check. Delete requires the existing styled confirmation and sends the observed revision to the existing DELETE endpoint (withdrawal, not hard deletion). No automatic retry on conflict. The feed/profile reload after success; detail returns to publisher profile.
- Existing membership, publisher/admin, Safety, restriction, audit, and storage rules are unchanged. Menu lookup is advisory; server mutation checks are authoritative. Test browser keyboard and dialog behavior, permission changes, stale revision, and deletion in all three views.
