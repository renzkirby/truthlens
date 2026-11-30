# Partner publication editorial refinement

- Use the existing institutional fact-check reading measure and Georgia headline typography for articles, not its authoritative verdict or fact-check indicators. Posts keep a social layout with no artificial headline.
- Order detail content as publisher, timestamp, kind/category, headline (article only), rich text, optional author byline, subtle source attribution, optional image and credit, comments/share. Original source link continues to use the existing safe URL helper.
- Reuse the existing Safety report dialog and endpoint through a shared publication options disclosure on cards and detail pages. Signed-out readers have copy link only; eligible contribution-restricted readers can still report. Server authorization, report credit and moderation are unchanged. The report dialog's factual-error hint no longer suggests submitting evidence directly on a partner publication.
- Inset the partner profile Posts panel using the same responsive gutters as existing profile activity. Existing Fact-Checks and About panels are unchanged.
- Headline is required on publication, optional while saving a draft; underlying title field unchanged. No new schema, storage, or dependency changes beyond previously introduced migration 0123.
- Manual verification required: public and Community routes, card and detail menus (mouse, Tab, Escape, arrow navigation, focus restoration), eligibility, report cancellation/submission, source attribution, mobile widths, dark theme and both profile/publication types.
