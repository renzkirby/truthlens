import test from "node:test";
import assert from "node:assert/strict";

import {
   ACCOUNT_ACTION_ANCHOR,
   accountDecisionHref,
   activePolicySection,
   communityAccessLabel,
   communityActionSubject,
   communityReviewLabel,
   normalizePolicyHash,
   policyHref,
   policyLoadErrorKind,
   ruleAnchorId,
} from "./communityGovernanceNavigation.js";

test("historical policy links retain their exact version and canonical rule", () => {
   assert.equal(
      policyHref("1.1", "HARASSMENT_TARGETED_ABUSE"),
      "/community-guidelines?version=1.1#rule-harassment-targeted-abuse",
   );
   assert.equal(policyHref("1.0", null), "/community-guidelines?version=1.0");
   assert.equal(policyHref("9.9", "IMPERSONATION_FRAUD"), "/community-guidelines?version=9.9#rule-impersonation-fraud");
});

test("new and old policy anchors resolve to the same rule", () => {
   const canonical = ruleAnchorId("HARASSMENT_TARGETED_ABUSE");
   assert.equal(canonical, "rule-harassment-targeted-abuse");
   assert.equal(normalizePolicyHash("#rule-harassment_targeted_abuse"), canonical);
   assert.equal(normalizePolicyHash("#rule-harassment-targeted-abuse"), canonical);
   assert.equal(normalizePolicyHash("#rule-harassment%5Ftargeted%5Fabuse"), canonical);
   assert.equal(normalizePolicyHash("#account-enforcement"), "account-enforcement");
});

test("malformed fragments and invalid rule codes are safe", () => {
   assert.equal(normalizePolicyHash("#%E0%A4%A"), "");
   assert.equal(normalizePolicyHash("#rule-%ZZ"), "");
   assert.equal(normalizePolicyHash(""), "");
   assert.equal(ruleAnchorId("bad/code"), "");
   assert.equal(policyHref("1.2", "bad/code"), "/community-guidelines?version=1.2");
});

test("account review links target the existing decision and account-action section", () => {
   const id = "22334455-6677-4890-8123-123456789abc";
   const path = "/community/moderation/outcomes/" + id;
   assert.equal(accountDecisionHref(id), path);
   assert.equal(accountDecisionHref(id, { review: true }), path + "#" + ACCOUNT_ACTION_ANCHOR);
   assert.equal(accountDecisionHref(null, { review: true }), "/community-standing");
});

test("unknown version is distinct from a network or server failure", () => {
   assert.equal(policyLoadErrorKind(404, "9.9"), "version_unavailable");
   assert.equal(policyLoadErrorKind(404, ""), "load_failed");
   assert.equal(policyLoadErrorKind(503, "1.1"), "load_failed");
   assert.equal(policyLoadErrorKind(undefined, "1.1"), "load_failed");
});

test("active policy section follows the reading position in document order", () => {
   const sections = [{ id: "first", top: -200 }, { id: "rule", top: 96 }, { id: "reviews", top: 350 }];
   assert.equal(activePolicySection(sections), "rule");
   assert.equal(activePolicySection(sections, 400), "reviews");
   assert.equal(activePolicySection(sections, -300), "first");
   assert.equal(activePolicySection([]), "");
   assert.equal(activePolicySection(sections, 120, true), "reviews");
   assert.equal(activePolicySection([], 120, true), "");
});

test("access labels require a recognized and consistent backend status", () => {
   for (const access of [undefined, {}, { status: "UNKNOWN" }, { status: "toString" }, { status: "FULL_ACCESS" }, { status: "FULL_ACCESS", can_contribute: false }]) {
      assert.equal(communityAccessLabel(access), null);
   }
   assert.equal(communityAccessLabel({ status: "FULL_ACCESS", can_contribute: true }), "Full access");
   assert.equal(communityAccessLabel({ status: "TEMPORARILY_RESTRICTED", can_contribute: false }), "Temporarily restricted");
   assert.equal(communityAccessLabel({ status: "INDEFINITELY_RESTRICTED", can_contribute: false }), "Restricted — no automatic end date");
});

test("review labels distinguish requests, active review, and final outcomes", () => {
   assert.equal(communityActionSubject("WARNING"), "warning");
   assert.equal(communityActionSubject("INDEFINITE_RESTRICTION"), "restriction");
   assert.equal(communityReviewLabel(null, "WARNING"), null);
   assert.equal(communityReviewLabel({ status: "SUBMITTED" }, "WARNING"), "Review requested");
   assert.equal(communityReviewLabel({ status: "UNDER_REVIEW" }, "WARNING"), "Under review");
   assert.equal(communityReviewLabel({ outcome: "UPHELD" }, "WARNING"), "The warning was kept");
   assert.equal(communityReviewLabel({ outcome: "REVERSED" }, "TEMPORARY_RESTRICTION"), "The restriction was overturned");
   assert.equal(communityReviewLabel({ status: "MOOT" }, "WARNING"), "Review closed because the original content removal was overturned");
});
