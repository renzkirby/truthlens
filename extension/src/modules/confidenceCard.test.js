import assert from "node:assert/strict";
import test from "node:test";
import { renderConfidenceCard } from "./confidenceCard.js";
import * as extension from "./confidenceExplanation.js";
import * as web from "../../../frontend/frontend/src/components/verification/confidenceExplanation.js";
import { getConfidenceLevel } from "./verdictPresentation.js";

const criterion = (key, title, status, description = "Plain language.") => ({ key, title, status, description });
const factual = [
   criterion("sources", "Source corroboration", "Corroborated"),
   criterion("quality", "Evidence quality", "Strong"),
   criterion("consistency", "Evidence consistency", "No major conflict found"),
];
const explanation = (criteria = factual, scope = "claim") => ({
   scope, criteria, limitation: "Evidence quality limits confidence.", caveat: "Confidence is not a guarantee.",
});
const result = (overrides = {}) => ({
   verdict: "FACT", ai_verdict: "FACT", confidence_score: 93, resolution_source: "AI",
   confidence_explanation: explanation(), score_context: "Old context", ...overrides,
});

test("compact disclosure is closed by default and displays public criteria only", () => {
   const html = renderConfidenceCard(result(), "FACT");
   assert.match(html, /<details class="truthlens-confidence-explanation">/);
   assert.doesNotMatch(html, /<details[^>]*\bopen\b/);
   assert.match(html, /Why this confidence score\?/);
   assert.match(html, /Why not higher\?/);
   assert.match(html, /Source corroboration/);
   assert.match(html, /Evidence quality/);
   assert.match(html, /Evidence consistency/);
   assert.match(html, /role="meter"/);
   assert.match(html, /aria-valuenow="93"/);
   assert.equal(html.split("Confidence is not a guarantee.").length - 1, 1);
   assert.doesNotMatch(html, /Old context|PRIMARY_EVALUATOR|base_score/);
});

test("untrusted descriptions, limitation, caveat and legacy context are escaped", () => {
   const dangerous = '<img src=x onerror="alert(1)"> & <script>';
   const html = renderConfidenceCard(result({
      confidence_explanation: { ...explanation([ { ...factual[0], description: dangerous }, ...factual.slice(1) ]),
         limitation: dangerous, caveat: dangerous },
   }), "FACT");
   assert.doesNotMatch(html, /<img|<script/);
   assert.match(html, /&lt;img src=x onerror=&quot;alert\(1\)&quot;&gt; &amp; &lt;script&gt;/);
   const legacy = renderConfidenceCard(result({ confidence_explanation: null, score_context: dangerous }), "FACT");
   assert.doesNotMatch(legacy, /<img|<script/);
   assert.match(legacy, /&lt;img/);
});

test("historical or invalid explanations keep the existing score context", () => {
   for (const value of [undefined, null, {}, { ...explanation(), origin_reason: "private" }, explanation([factual[0]])]) {
      const html = renderConfidenceCard(result({ confidence_explanation: value }), "FACT");
      assert.match(html, /Old context/);
      assert.doesNotMatch(html, /<details/);
   }
   assert.match(renderConfidenceCard(result({ confidence_score: 70, confidence_explanation: null, score_context: null }), "FACT"), /Moderate confidence based on the available evidence/);
});

test("missing and invalid scores do not become zero; genuine zero remains visible", () => {
   for (const value of [null, undefined, "", " ", false, true, [], {}, NaN, Infinity, -1, 101]) {
      const html = renderConfidenceCard(result({ confidence_score: value }), "FACT");
      assert.match(html, /AI confidence unavailable/);
      assert.doesNotMatch(html, /role="meter"|<details/);
      assert.equal(getConfidenceLevel(value), "Unavailable");
   }
   for (const value of [0, "0"]) {
      const html = renderConfidenceCard(result({ confidence_score: value }), "FACT");
      assert.match(html, /aria-valuenow="0"/);
      assert.match(html, /0%/);
   }
});

test("rounded score matches Verify Page while bar retains recorded value", () => {
   const html = renderConfidenceCard(result({ confidence_score: 93.4 }), "FACT");
   assert.match(html, /aria-valuenow="93"/);
   assert.match(html, /width: 93.4%/);
   assert.match(html, />93%<\/div>/);
});

test("human, institutional, out-of-scope and incomplete results have no AI confidence section", () => {
   for (const overrides of [
      { resolution_source: "OFFICIAL_FACT_CHECK" }, { resolution_source: "ADJUDICATION" },
      { final_verdict: "FACT" }, { resolution_source: "OTHER" },
      ...["PENDING", "RUNNING", "FAILED", "CANCELLED", "ABSTAINED"].map((run_status) => ({ run_status })),
   ]) {
      assert.equal(renderConfidenceCard(result(overrides), "FACT"), "");
   }
   assert.equal(renderConfidenceCard(result(), "OUT_OF_SCOPE"), "");
   assert.equal(renderConfidenceCard(result(), "PENDING"), "");
   assert.match(renderConfidenceCard(result({ resolution_source: "COMMUNITY_THREAD" }), "FACT"), /<details/);
});

test("adaptive contextual, satire, unverified and image explanations", () => {
   for (const [verdict, scope, criteria, expected] of [
      ["MISLEADING", "claim", [...factual.slice(0, 2), criterion("context", "Claim context", "Established")], "Claim context"],
      ["SATIRE", "claim", [criterion("context", "Satire origin", "Identified")], "Satire origin"],
      ["UNVERIFIED", "claim", [criterion("sufficiency", "Evidence sufficiency", "Inconclusive")], "Evidence sufficiency"],
      ["MISLEADING", "image", [criterion("image", "Image analysis", "AI-generation indicators")], "IMAGE ANALYSIS CONFIDENCE"],
      ["FACT", "claim", [criterion("assessment", "Available evidence", "Limited breakdown")], "Available evidence"],
   ]) {
      const html = renderConfidenceCard(result({ verdict, ai_verdict: verdict, confidence_explanation: explanation(criteria, scope) }), verdict);
      assert.ok(html.includes(expected));
      assert.match(html, /<details/);
      if (scope === "image") assert.doesNotMatch(html, /Source corroboration/);
   }
});

test("extension and Verify Page parsers agree on valid, malformed, cached and authoritative payloads", () => {
   const samples = [
      result(), result({ resolution_source: "COMMUNITY_THREAD" }),
      result({ run_status: "COMPLETED" }), result({ final_verdict: "FACT" }),
      result({ resolution_source: "OFFICIAL_FACT_CHECK" }), result({ confidence_score: null }),
      result({ confidence_explanation: null }),
      result({ confidence_explanation: { ...explanation(), criteria: [factual[0], factual[0]] } }),
      result({ verdict: "FAKE" }), result({ run_status: "CANCELLED" }),
      result({ confidence_explanation: explanation([criterion("sufficiency", "Evidence sufficiency", "Inconclusive")]),
         verdict: "UNVERIFIED", ai_verdict: "UNVERIFIED" }),
      result({ confidence_explanation: explanation([criterion("image", "Image analysis", "AI-generation indicators")], "image"),
         verdict: "MISLEADING", ai_verdict: "MISLEADING" }),
   ];
   for (const sample of samples) {
      const displayedVerdict = sample.final_verdict || sample.verdict;
      assert.deepEqual(extension.getConfidenceExplanation(sample, displayedVerdict), web.getConfidenceExplanation(sample, displayedVerdict));
   }
   for (const value of [null, undefined, false, "", 0, 59, 60, 79, 80, 100, 101]) {
      assert.equal(extension.readConfidenceScore(value), web.readConfidenceScore(value));
   }
});
