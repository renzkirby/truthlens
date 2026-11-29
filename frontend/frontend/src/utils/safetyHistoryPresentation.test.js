import test from "node:test";
import assert from "node:assert/strict";
import { safetyResourceLabel, safetyPersonalAuthorityLabel } from "./safetyHistoryPresentation.js";

test("Safety case and account records retain distinct labels", () => {
   assert.equal(safetyResourceLabel({ domain: "SAFETY", resource: { type: "MODERATION_CASE" } }), "Safety case");
   assert.equal(safetyResourceLabel({ domain: "SAFETY", resource: { type: "USER_ACCOUNT" } }), "User account");
   assert.equal(safetyResourceLabel({ domain: "SAFETY", resource: { type: "UNKNOWN" } }), null);
   assert.equal(safetyResourceLabel({ domain: "GOVERNANCE", resource: { type: "USER_ACCOUNT" } }), null);
});

test("only personal Safety requests receive the personal authority label", () => {
   assert.equal(safetyPersonalAuthorityLabel({ domain: "SAFETY", authority: { scope: "PERSONAL" } }), "Personal (user request)");
   assert.equal(safetyPersonalAuthorityLabel({ domain: "SAFETY", authority: { scope: "PLATFORM" } }), null);
   assert.equal(safetyPersonalAuthorityLabel({ domain: "GOVERNANCE", authority: { scope: "PERSONAL" } }), null);
});
