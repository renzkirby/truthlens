import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { LANDING_PAGE_DEFAULTS } from "./landingPageDefaults.js";
import {
   landingPageFieldLimit, landingPageFieldPath, readLandingPageContent,
   readLandingPageManagement, replaceLandingPageField, validateLandingPageDraft,
} from "./landingPageContent.js";

test("frontend fallback mirrors the backend's existing content", () => {
   const url = new URL("../../../../../backend/truthlens_backend/api/landing_page_defaults.json", import.meta.url);
   const backend = JSON.parse(readFileSync(url, "utf8"));
   assert.deepEqual(LANDING_PAGE_DEFAULTS, backend);
   assert.equal(validateLandingPageDraft(backend).valid, true);
});

test("only complete supported published content is accepted", () => {
   assert.deepEqual(readLandingPageContent({ schema_version: 1, content: LANDING_PAGE_DEFAULTS }), LANDING_PAGE_DEFAULTS);
   assert.equal(readLandingPageContent({ schema_version: 2, content: LANDING_PAGE_DEFAULTS }), null);
   assert.equal(readLandingPageContent({ schema_version: 1, content: { hero: {} } }), null);
   const extra = { ...LANDING_PAGE_DEFAULTS, html: "<script>" };
   assert.equal(readLandingPageContent({ schema_version: 1, content: extra }), null);
   assert.equal(readLandingPageContent(null), null);
});

test("managed fields are independently edited without mutating the source", () => {
   const updated = replaceLandingPageField(LANDING_PAGE_DEFAULTS, ["features", "cards", 1, "tags", 2], "Research");
   assert.equal(updated.features.cards[1].tags[2], "Research");
   assert.equal(updated.features.cards[2].tags[0], "Evidence");
   assert.equal(LANDING_PAGE_DEFAULTS.features.cards[1].tags[2], "Evidence");
});

test("client validation reports paths and canonicalizes text", () => {
   const draft = replaceLandingPageField(LANDING_PAGE_DEFAULTS, ["hero", "title"], "  New   heading  ");
   assert.equal(validateLandingPageDraft(draft).content.hero.title, "New heading");
   const invalid = replaceLandingPageField(draft, ["hero", "badge"], "x".repeat(81));
   assert.ok(validateLandingPageDraft(invalid).errors["content.hero.badge"]);
   assert.equal(landingPageFieldPath(["features", "cards", 0, "tags", 1]), "content.features.cards[0].tags[1]");
   assert.equal(landingPageFieldLimit("content.features.cards[0].tags[1]"), 80);
   assert.equal(landingPageFieldLimit("content.features.cards[0].description"), 800);
   assert.equal(landingPageFieldLimit("content.hero.note_description"), 180);
});

test("management payload requires both a complete draft and public snapshot", () => {
   const payload = {
      generation: 0, schema_version: 1, draft: LANDING_PAGE_DEFAULTS,
      has_unpublished_changes: false,
      published: { version: 0, schema_version: 1, content: LANDING_PAGE_DEFAULTS },
   };
   assert.deepEqual(readLandingPageManagement(payload), payload);
   assert.equal(readLandingPageManagement({ ...payload, generation: -1 }), null);
   assert.equal(readLandingPageManagement({ ...payload, published: {} }), null);
});
