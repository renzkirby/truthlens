# Checkpoint 4B.1 — Public reading experience

Checkpoint 4A passed 38 focused and 295 selected regression tests locally.

- Mixed Community feed integrates typed partner cards without replacing existing discussion cards or endpoints. The All / Discussions / Partner Posts filters use the server's shared cursor contract; claim-specific filters apply to discussions.
- Organization profile adds keyboard-accessible Posts tab and bounded pagination. Stable public detail pages show institutional attribution, rich text, media, republication source, personal comments, replies, edit/withdraw and shared report dialog.
- No new libraries or migrations in this checkpoint. Frontend and backend are integrated automatically; no activation environment variables. Do not deploy or merge this incomplete feature branch. Use an isolated, migrated test database for runtime testing.
- Pending: composer/shared draft management, authenticated image previews, management entry points, Safety frontend and policy, UI accessibility/UX review, storage and PostgreSQL verification. Existing API and frontend tests/build need local execution. Do not merge.
