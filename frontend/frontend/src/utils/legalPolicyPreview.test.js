import test from "node:test";
import assert from "node:assert/strict";
import { agreementFor, agreementMatches, documentPath, matchesDocumentQuery, canRetryPolicyLoad, LEGAL_PREVIEW_ENABLED, policyStatusFromResponse, isPolicyAgreementError, policyStateForSession } from "./legalPolicyPreview.js";
const docs = { terms: { version: "1.0", digest: "a".repeat(64) }, privacy: { version: "1.0", digest: "b".repeat(64) } };
test("draft review is included in all website builds", () => {
   assert.equal(LEGAL_PREVIEW_ENABLED, true);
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

test("only a confirmed backend requirement permits the agreement dialog", () => {
   assert.deepEqual(policyStatusFromResponse(null), { kind: "error" });
   assert.deepEqual(policyStatusFromResponse({ preview: true, documents: docs }), { kind: "error" });
   assert.deepEqual(policyStatusFromResponse({ preview: true, required: false, documents: docs }), { kind: "accepted" });
   assert.deepEqual(policyStatusFromResponse({ preview: true, required: true, documents: docs }), { kind: "required", documents: docs });
});
test("registration preserves the checkbox for unrelated validation errors", () => {
   assert.equal(isPolicyAgreementError(400, { detail: "Username unavailable" }), false);
   assert.equal(isPolicyAgreementError(400, { code: "LEGAL_DOCUMENTS_CHANGED" }), true);
   assert.equal(isPolicyAgreementError(400, { code: "LEGAL_AGREEMENT_REQUIRED" }), true);
   assert.equal(isPolicyAgreementError(500, { code: "LEGAL_DOCUMENTS_CHANGED" }), false);
});

test("a confirmed policy state cannot be reused by another account or authentication generation", () => {
   const stored = { session: "1:42", state: { kind: "accepted" } };
   assert.deepEqual(policyStateForSession(stored, "1:42"), { kind: "accepted" });
   assert.deepEqual(policyStateForSession(stored, "2:42"), { kind: "loading" });
   assert.deepEqual(policyStateForSession(stored, "1:43"), { kind: "loading" });
   assert.deepEqual(policyStateForSession(stored, null), { kind: "loading" });
   assert.deepEqual(policyStateForSession(null, "1:42"), { kind: "loading" });
});
