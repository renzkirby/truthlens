import test from "node:test";
import assert from "node:assert/strict";
import { safetyResourceLabel, safetyPersonalAuthorityLabel, safetyActionCategory } from "./safetyHistoryPresentation.js";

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

test("Safety activity categories depend on action, not resource, and remain scoped", () => {
   assert.equal(safetyActionCategory({ domain: "SAFETY", action_type: "COMMUNITY_ENFORCEMENT_BASIS_REVERSED", resource: { type: "MODERATION_CASE" } }), "Account Enforcement");
   assert.equal(safetyActionCategory({ domain: "SAFETY", action_type: "SAFETY_CONTENT_REMOVED" }), "Content Moderation");
   assert.equal(safetyActionCategory({ domain: "SAFETY", action_type: "PLATFORM_SAFETY_MODERATOR_REVOKED" }), null);
   assert.equal(safetyActionCategory({ domain: "GOVERNANCE", action_type: "SAFETY_CONTENT_REMOVED" }), null);
});
