import assert from "node:assert/strict";
import { test } from "node:test";
import {
   safetyContentLabel, safetyContentIcon, safetyCaseStatusLabel, safetyRoute,
   safetyViewParams, safetyCaseParams, isPartnerSafetyTarget, partnerSafetyReversalLabel,
} from "./safetyReviewNavigation.js";

test("Safety Review opens content by default and honors account navigation", () => {
   assert.deepEqual(safetyRoute(new URLSearchParams()), { view: "content", caseId: null });
   assert.deepEqual(safetyRoute(new URLSearchParams("view=accounts")), { view: "accounts", caseId: null });
   assert.equal(safetyRoute(new URLSearchParams("view=unknown")).view, "content");
});

test("legacy case links take precedence and retain the history origin", () => {
   const old = new URLSearchParams("case=abc&source=history");
   assert.deepEqual(safetyRoute(old), { view: "content", caseId: "abc" });
   assert.equal(safetyRoute(new URLSearchParams("view=accounts&case=abc")).view, "content");
   const same = safetyCaseParams(old, "abc");
   assert.equal(same.get("source"), "history");
   assert.equal(same.get("view"), "content");
   assert.equal(safetyCaseParams(old, "xyz").has("source"), false);
   assert.equal(safetyCaseParams(old, null).has("case"), false);
   assert.equal(safetyCaseParams(old, null).has("source"), false);
   assert.equal(safetyViewParams("accounts").toString(), "view=accounts");
});

test("content and status labels do not expose internal enum values", () => {
   assert.equal(safetyContentLabel("THREAD"), "Discussion");
   assert.equal(safetyContentLabel("COMMENT"), "Comment");
   assert.equal(safetyContentLabel("EVIDENCE"), "Evidence");
   assert.equal(safetyContentLabel("UNKNOWN"), "Content");
   assert.equal(safetyCaseStatusLabel("OPEN"), "Awaiting review");
   assert.equal(safetyCaseStatusLabel("REOPENED"), "Reopened");
   assert.equal(safetyCaseStatusLabel("REOPENED", true), "Review requested");
   assert.equal(safetyCaseStatusLabel("IN_REVIEW", true), "In review");
   assert.equal(safetyCaseStatusLabel("ESCALATED"), "Escalated");
   assert.equal(safetyCaseStatusLabel("CANCELLED"), "Cancelled");
   assert.equal(safetyCaseStatusLabel("UNKNOWN"), "Status unavailable");
   assert.equal(safetyContentLabel("__proto__"), "Content");
});

test("content types have distinct supplemental icons and safe fallbacks", () => {
   assert.equal(safetyContentIcon("THREAD"), "messages-square");
   assert.equal(safetyContentIcon("COMMENT"), "message-square");
   assert.equal(safetyContentIcon("EVIDENCE"), "file-text");
   assert.equal(safetyContentIcon("UNKNOWN"), null);
   assert.equal(safetyContentIcon("__proto__"), null);
});

test("partner Safety labels distinguish reversal from public restoration", () => {
   assert.equal(safetyContentLabel("PARTNER_POST"), "Partner post or article");
   assert.equal(safetyContentLabel("PARTNER_COMMENT"), "Partner publication comment");
   assert.equal(isPartnerSafetyTarget("PARTNER_POST"), true);
   assert.equal(isPartnerSafetyTarget("COMMENT"), false);
   assert.equal(partnerSafetyReversalLabel("PARTNER_COMMENT"), "Removal reversed");
   assert.equal(partnerSafetyReversalLabel("THREAD"), "Content restored");
});
