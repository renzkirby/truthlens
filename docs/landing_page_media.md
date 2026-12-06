# Landing Page media storage

The CMS stores orientation-corrected, metadata-stripped WebP sources and immutable cropped derivatives in one dedicated private Supabase Storage bucket. The source is a normalized copy (up to 4096 pixels on its longest side), not the original unmodified upload.

## Deployment

- Back up the intended application database and apply migrations 0124_landing_page_content through 0126_landing_page_showcase. The draft schema data migration in 0126 is intentionally irreversible.
- Use the existing server-side SUPABASE_URL and SUPABASE_SERVICE_KEY variables.
- Optionally set SUPABASE_LANDING_PAGE_MEDIA_BUCKET to a dedicated bucket name (default: landing-page-media).
- Verify the environment and Supabase project before running the explicit provisioning command:

```sh
python manage.py setup_landing_page_media
```

The command creates a private bucket allowing only image/webp with a 16 MiB per-object limit, or validates an existing bucket. It never changes an existing bucket and is disabled in APP_ENV=test. Storage object policies are not inspected or changed; check that anonymous/authenticated clients cannot directly read or write this bucket. No service key should be exposed to frontend code.

The maximum incoming image size is 10 MiB. Ensure the reverse proxy and any application gateway permit that upload size plus multipart overhead, while retaining request size/time limits.

## Lifecycle and access

- Uploads and re-crops write a new immutable rendition, then update the saved draft with a generation check. The previous published revision is unaffected.
- Source uploads accept static JPEG, PNG or WebP with both dimensions at least 64 pixels, a longest side at most 8192 pixels and at most 32 million pixels. A normalized 4096px source is retained. Images are not enlarged by the server.
- Hero crops use an 8:5 aspect ratio; Showcase crops use 16:9. Rendered widths are at most 480, 960 and 1600 pixels, bounded by the crop's native width.
- Draft bytes and normalized sources are available only to active platform administrators and only for the current draft's slot references. Public media reads check the current published revision and return only its derivatives. Previous publication references are retained in the database and storage, but their media URLs are no longer served anonymously after a new publication.
- Storage I/O takes place outside the mutation's database locks; authority and generation are rechecked before commit. Failed or ambiguous staging uploads are cleaned up on a best-effort basis when the corresponding database record is absent.
- Committed sources and renditions are intentionally retained, including removed or replaced draft media. A later operator-controlled retention/reconciliation policy can safely remove assets unreferenced by any draft or historical publication. Do not manually delete referenced objects.
- Public media is proxied through the API with no-store headers. Public content reads have a separate 60 requests/minute budget; public media reads have a shared 120 requests/minute budget across both slots, per DRF client identity. These are abuse-control limits, not concurrency limits. Verify trusted proxy/client identity configuration and measure media latency and backend load before production rollout; caching or controlled CDN delivery may be evaluated without exposing unpublished content.

## Production smoke checks

- Verify bucket object policies deny direct anonymous and ordinary authenticated reads/writes. A private bucket setting alone does not validate RLS policies.
- Confirm the public text endpoint works before enabling imagery. Test upload, crop, private draft preview, publication and default restoration using non-sensitive test imagery.
- Verify anonymous requests to draft/source URLs are denied, current published derivatives are served, and old revision URLs stop serving after publication. Check same-origin preview framing and reverse-proxy upload limits.
- Measure public image request latency and backend resource usage with both slots enabled; watch for storage failures and HTTP 429 responses from shared networks. Keep the original built-in Hero and hidden Showcase available as a fallback while assessing production delivery.

## Offline regression tests

```sh
python manage.py test api.tests.management.test_landing_page_content api.tests.management.test_landing_page_media api.tests.management.test_setup_landing_page_media api.tests.management.test_management_governance_audit --keepdb --settings=truthlens_backend.test_settings
```

The tests mock storage; the live Supabase bucket is not required. The crop editor and public image rendering are integrated. Apply migration 0126_landing_page_showcase as well; it upgrades the editable draft schema to version 2 without modifying previous published snapshots. The data migration is intentionally irreversible; back up the application database before upgrading.

## Editor workflow

- Save or discard unsaved text edits before uploading or re-cropping an image. Applying a crop saves it to the private draft. Removing images and restoring section/page defaults are staged until Save draft; the text and requested removals commit together.
- The Hero falls back to its built-in extension illustration when no image is attached.
- Showcase is hidden by default. Enable it and provide an image before publication. Disabling the Showcase hides its media without removing the draft asset.
- Desktop/mobile preview uses the same renderer in a protected same-origin frame. Mobile preview is capped at 390 CSS pixels; desktop uses the available browser width. Verify the application's deployment frame policy allows same-origin embedding.
- New file previews use browser-decoded dimensions and approximate the server's normalized source geometry; the saved draft preview displays actual server-generated derivatives. Touch drag and slider controls are supported; pinch zoom is not implemented.
