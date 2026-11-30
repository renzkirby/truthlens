# Partner publication manual-test refinements

- Styled in-app confirmation dialogs for publishing, leaving/discarding, switching format, reload, withdrawal and comment removal. Native beforeunload protection is retained; browser history/programmatic navigation is not fully intercepted.
- File picker and one-image drag/drop use the same existing limits, sanitization and rights checks. Optional image description and credit remain available under Image details. Migration 0123 relaxes only the nonempty description constraint; stored descriptions are retained. Do not reverse after creating images without descriptions unless those records are remediated.
- Partner feed cards have dedicated padded header/body/footer, compact logo and bounded noncropped media. Post text precedes the image; article titles precede cover images and excerpts follow.
- Republication format and source URL are individually validated and focus moves to the first invalid field. Backend remains authoritative for URL validity and permissions.
- Apply 0123 before testing description-free uploads. No bucket changes or new environment variables.
- Run targeted backend tests and frontend tests/build, then verify dialogs, picker/drop, optional metadata, article field errors and responsive cards in the browser.
