import assert from "node:assert/strict";
import test from "node:test";
import {
   readConfidenceScore,
   readConfidenceExplanation,
   getConfidenceExplanation,
   getConfidenceLevel,
   getLegacyConfidenceContext,
} from "./confidenceExplanation.js";

const row = (key, title, status) => ({ key, title, status, description: "Plain-language description." });
const source = row("sources", "Source corroboration", "Corroborated");
const quality = row("quality", "Evidence quality", "Strong");
const consistency = row("consistency", "Evidence consistency", "No major conflict found");
const explanation = (criteria = [source, quality, consistency], scope = "claim") => ({
   scope, criteria, limitation: "Evidence quality limits confidence.", caveat: "Confidence is not a guarantee.",
});
const result = (overrides = {}) => ({
   verdict: "FACT", ai_verdict: "FACT", confidence_score: 93,
   resolution_source: "AI", confidence_explanation: explanation(), ...overrides,
});

test("numeric score preserves zero and rejects missing or invalid values", () => {
   for (const value of [null, undefined, "", " ", false, true, [], {}, NaN, Infinity, -1, 101]) {
      assert.equal(readConfidenceScore(value), null);
   }
   for (const value of [0, "0", 93, "93", 93.5, 100]) {
      assert.equal(readConfidenceScore(value), Number(value));
   }
});

test("factual criteria retain backend wording and map to neutral presentation metadata", () => {
   const parsed = getConfidenceExplanation(result(), "FACT");
   assert.equal(parsed.scope, "claim");
   assert.deepEqual(parsed.criteria.map(({ key }) => key), ["sources", "quality", "consistency"]);
   assert.equal(parsed.criteria[0].description, source.description);
   assert.equal(parsed.criteria[1].tone, "success");
   assert.equal(parsed.criteria[2].status, "No major conflict found");
   assert.equal(parsed.limitation, explanation().limitation);
});

test("negative and uncertain criteria are represented with their own text and tone", () => {
   const value = explanation([
      row("sources", "Source corroboration", "Limited"),
      row("quality", "Evidence quality", "Moderate"),
      row("consistency", "Evidence consistency", "Strong conflict"),
   ]);
   const parsed = readConfidenceExplanation(value, "FAKE");
   assert.deepEqual(parsed.criteria.map(({ tone }) => tone), ["warning", "warning", "critical"]);
});

test("contextual verdicts use only the applicable context criterion", () => {
   for (const [verdict, title] of [["MISLEADING", "Claim context"], ["SATIRE", "Satire origin"]]) {
      const value = explanation([source, quality, row("context", title, "Established")]);
      assert.equal(readConfidenceExplanation(value, verdict).criteria[2].title, title);
      assert.equal(readConfidenceExplanation(explanation(), verdict), null);
   }
   assert.ok(readConfidenceExplanation(explanation([row("context", "Satire origin", "Identified")]), "SATIRE"));
   assert.equal(readConfidenceExplanation(explanation([row("context", "Satire origin", "Identified")]), "MISLEADING"), null);
});

test("unverified, image-only and limited breakdowns have distinct criteria", () => {
   const insufficient = explanation([row("sufficiency", "Evidence sufficiency", "Inconclusive")]);
   const image = explanation([row("image", "Image analysis", "AI-generation indicators")], "image");
   const limited = explanation([row("assessment", "Available evidence", "Limited breakdown")]);
   assert.ok(readConfidenceExplanation(insufficient, "UNVERIFIED"));
   assert.ok(readConfidenceExplanation(image, "MISLEADING"));
   assert.ok(readConfidenceExplanation(limited, "FACT"));
   assert.equal(readConfidenceExplanation(image, "FACT"), null);
   assert.equal(readConfidenceExplanation(explanation(), "UNVERIFIED"), null);
});

test("historical and malformed explanations fall back as a whole", () => {
   for (const value of [
      null, undefined, {}, [], { ...explanation(), scope: "unknown" },
      { ...explanation(), criteria: [] },
      { ...explanation(), criteria: [source, source] },
      { ...explanation(), criteria: [source, quality, { ...consistency, status: "Perfect" }] },
      { ...explanation(), limitation: "" },
      { ...explanation(), caveat: null },
      { ...explanation(), criteria: [source, quality, { ...consistency, description: "x".repeat(1201) }] },
      { ...explanation(), criteria: [source, quality, row("__proto__", "Unknown", "Unknown")] },
      { ...explanation(), origin_reason: "internal" },
      { ...explanation(), criteria: [{ ...source, base_score: 99 }, quality, consistency] },
   ]) {
      assert.equal(readConfidenceExplanation(value, "FACT"), null);
   }
   assert.equal(getConfidenceExplanation(result({ confidence_explanation: undefined }), "FACT"), null);
});

test("official, adjudicated and unfinished results never get an AI explanation", () => {
   for (const override of [
      { resolution_source: "OFFICIAL_FACT_CHECK" },
      { resolution_source: "ADJUDICATION" },
      { resolution_source: "OTHER" },
      { final_verdict: "FACT" },
      { run_status: "RUNNING" },
      { run_status: "CANCELLED" },
      { run_status: "FAILED" },
      { run_status: "ABSTAINED" },
      { confidence_score: null },
      { verdict: "FAKE" },
   ]) {
      assert.equal(getConfidenceExplanation(result(override), "FACT"), null);
   }
   assert.ok(getConfidenceExplanation(result({ resolution_source: "COMMUNITY_THREAD" }), "FACT"));
   assert.ok(getConfidenceExplanation(result({ run_status: "COMPLETED" }), "FACT"));
   assert.equal(getConfidenceExplanation(result(), "FAKE"), null);
});

test("legacy context stays intact and fallback labels match confidence bands", () => {
   assert.equal(getLegacyConfidenceContext("Original saved score context.", 93), "Original saved score context.");
   for (const [score, level] of [[0, "Low"], [59, "Low"], [60, "Moderate"], [79, "Moderate"], [80, "High"]]) {
      assert.equal(getConfidenceLevel(score), level);
      assert.ok(getLegacyConfidenceContext(null, score).startsWith(level));
   }
});
