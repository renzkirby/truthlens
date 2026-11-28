import test from "node:test";
import assert from "node:assert/strict";

import {
   ACCOUNT_ACTION_ANCHOR,
   accountDecisionHref,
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
