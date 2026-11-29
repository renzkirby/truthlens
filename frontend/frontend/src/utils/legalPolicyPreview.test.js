import test from "node:test";
import assert from "node:assert/strict";
import { agreementFor, agreementMatches, documentPath, matchesDocumentQuery, canRetryPolicyLoad, LEGAL_PREVIEW_ENABLED } from "./legalPolicyPreview.js";
const docs = { terms: { version: "1.0", digest: "a".repeat(64) }, privacy: { version: "1.0", digest: "b".repeat(64) } };
test("preview is disabled outside Vite development mode", () => {
   assert.equal(LEGAL_PREVIEW_ENABLED, false);
});
test("agreement includes exact versions and digests for both documents", () => {
   const agreement = agreementFor(docs);
   assert.equal(agreement.accepted, true);
   assert.deepEqual(agreement.documents, docs);
   assert.equal(agreementMatches(agreement, docs), true);
   assert.equal(agreementMatches({ ...agreement, accepted: false }, docs), false);
   assert.equal(agreementMatches(agreement, { ...docs, privacy: { ...docs.privacy, digest: "c".repeat(64) } }), false);
   assert.equal(agreementFor({ terms: docs.terms }), null);
});
test("document links target the exact reviewed content and reject stale or incomplete selectors", () => {
   const url = new URL(documentPath("privacy", docs.privacy), "https://truthlens.social");
   assert.equal(url.pathname, "/privacy-policy");
   assert.equal(matchesDocumentQuery(docs.privacy, url.search), true);
   assert.equal(matchesDocumentQuery(docs.privacy, "?version=1.0"), false);
   assert.equal(matchesDocumentQuery(docs.terms, url.search), false);
   assert.equal(matchesDocumentQuery(docs.privacy, ""), true);
   assert.equal(documentPath("unknown"), null);
});

test("only transient policy read failures are eligible for a bounded retry", () => {
   for (const status of [null, 408, 500, 502, 503, 504]) assert.equal(canRetryPolicyLoad({ status }), true);
   for (const status of [400, 401, 403, 404, 409, 429]) assert.equal(canRetryPolicyLoad({ status }), false);
});
