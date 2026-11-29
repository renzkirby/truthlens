# Checkpoint 4B.1 — Public reading experience

Checkpoint 4A passed 38 focused and 295 selected regression tests locally.

- Mixed Community feed integrates typed partner cards without replacing existing discussion cards or endpoints. The All / Discussions / Partner Posts filters use the server's shared cursor contract; claim-specific filters apply to discussions.
- Organization profile adds keyboard-accessible Posts tab and bounded pagination. Stable public detail pages show institutional attribution, rich text, media, republication source, personal comments, replies, edit/withdraw and shared report dialog.
- No new libraries or migrations. Both frontend and backend remain default-off. Frontend VITE_PARTNER_COMMUNITY_PUBLISHING_ENABLED=true is for isolated development only; the existing backend setting must be explicitly enabled in a safe environment. Do not enable in production.
- Pending: composer/shared draft management, authenticated image previews, management entry points, Safety frontend and policy, UI accessibility/UX review, storage and PostgreSQL verification. Existing API and frontend tests/build need local execution. Do not merge.
