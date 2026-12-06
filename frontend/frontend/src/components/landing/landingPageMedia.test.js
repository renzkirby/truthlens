import assert from "node:assert/strict";
import { test } from "node:test";
import { cropGeometry, DEFAULT_CROP, normalizedSourceSize, readLandingPageMedia, cropTravel, cropCenterForTravel } from "./landingPageMedia.js";

test("crop geometry clamps centers and preserves the slot ratio", () => {
   const crop = cropGeometry("hero", 1200, 800, { center_x: 0, center_y: 1, zoom: 2 });
   assert.equal(crop.width, 600);
   assert.equal(crop.height, 375);
   assert.equal(crop.left, 0);
   assert.equal(crop.top + crop.height, 800);
   const portrait = cropGeometry("showcase", 400, 800, DEFAULT_CROP);
   assert.equal(portrait.width * 9, portrait.height * 16);
   assert.ok(portrait.top > 0);
});

test("source dimensions are normalized without artificial enlargement", () => {
   assert.deepEqual(normalizedSourceSize(5000, 1000), { width: 4096, height: 819 });
   assert.deepEqual(normalizedSourceSize(120, 180), { width: 120, height: 180 });
});

test("media payloads require valid IDs, widths, and draft metadata", () => {
   const hero = { id: "7ac96120-a12f-4a7f-80c8-b2af202fa0a2", alt: "Example", width: 480, height: 300,
      variants: [{ width: 480, height: 300 }] };
   const payload = { hero, showcase: null };
   assert.deepEqual(readLandingPageMedia(payload), payload);
   assert.equal(readLandingPageMedia(payload, true), null);
   assert.equal(readLandingPageMedia({ hero: { ...hero, id: "../" }, showcase: null }), null);
   assert.equal(readLandingPageMedia({ hero: { ...hero, variants: [{ width: 9999, height: 1 }] }, showcase: null }), null);
   const draft = { hero: { ...hero, source_width: 1200, source_height: 800, crop: DEFAULT_CROP }, showcase: null };
   assert.deepEqual(readLandingPageMedia(draft, true), draft);
});

test("position sliders map the full range to actual crop travel", () => {
   assert.deepEqual(cropTravel(1200, 600, 0), { available: true, value: 0 });
   assert.deepEqual(cropTravel(1200, 600, 600), { available: true, value: 1 });
   assert.equal(cropCenterForTravel(1200, 600, 0), 0.25);
   assert.equal(cropCenterForTravel(1200, 600, 1), 0.75);
   assert.deepEqual(cropTravel(600, 600, 0), { available: false, value: 0.5 });
   assert.equal(cropCenterForTravel(600, 600, 1), 0.5);
   for (const value of [0, 0.25, 0.5, 0.75, 1]) {
      const center = cropCenterForTravel(1200, 600, value);
      const geometry = cropGeometry("hero", 1200, 800, { center_x: center, center_y: 0.5, zoom: 2 });
      assert.equal(cropTravel(1200, geometry.width, geometry.left).value, value);
   }
});
