import assert from "node:assert/strict";
import test from "node:test";
import { normalizeReportSources, readConfidenceReport, prioritizeReportSources, sourceRelationships, sourceCardId, formatQuality } from "./confidenceReport.js";

const card = (url, title = "Evidence") => ({ url, title, provenance: "PERSISTED_EVIDENCE" });
const criterion = (key, title, status) => ({ key, title, status, description: "Plain language." });
const criteria = [
   criterion("sources", "Source corroboration", "Corroborated"),
   criterion("quality", "Evidence quality", "Strong"),
   criterion("consistency", "Evidence consistency", "No major conflict found"),
];
const contributing = (source_index, quality = 83) => ({
   source_index, quality, relationship: "Supports the claim", contributes: true, conflict: null,
});
const payload = (overrides = {}) => ({
   scope: "claim", criteria, limitation: "Some limitations remain.", caveat: "Not a guarantee.",
   assessment_verdict: "FACT", confidence_score: 93, contributing_source_count: 2,
   average_evidence_quality: 83, source_attribution: [contributing(1), contributing(2)], ...overrides,
});
const claim = (raw = payload(), overrides = {}) => ({ ai_verdict: "FACT", consensus_score: 93, confidence_analysis: raw, ...overrides });
const normalized = normalizeReportSources([card("https://example.org/a"), card("https://example.org/a"), card("https://example.org/b")]);

test("original indices survive exact duplicate normalization", () => {
   assert.equal(normalized.sources.length, 2);
   assert.deepEqual([...normalized.byOriginalIndex.values()], [0, 0, 1]);
   const report = readConfidenceReport(claim(), normalized);
   assert.deepEqual(report.attribution.map((row) => row.displayIndex), [0, 1]);
   assert.equal(report.contributingSourceCount, 2);
   assert.equal(sourceCardId(1), "ai-report-source-1");
});

test("different paths and provenance are not conflated", () => {
   const value = normalizeReportSources([
      "https://example.org/A", card("https://example.org/A"), card("https://example.org/a"),
      card("https://example.org/A#section"), card("https://user:pass@example.org/a"),
   ]);
   assert.equal(value.sources.length, 5);
   assert.equal(value.sources[4].url, null);
   assert.equal(value.sources[0].provenance, null);
});

test("multiple source identities and relationships may point to the same card", () => {
   const report = readConfidenceReport(claim(payload({
      criteria: [...criteria.slice(0, 2), criterion("consistency", "Evidence consistency", "Strong conflict")],
      confidence_score: 75,
      source_attribution: [contributing(0), contributing(1),
         { source_index: 1, quality: 90, relationship: "Conflicting evidence", contributes: false, conflict: "Strong" }],
   }), { consensus_score: 75 }), normalized);
   assert.equal(report.attribution.length, 3);
   assert.deepEqual(sourceRelationships(report, 0), [
      { relationship: "Supports the claim", contributes: true, count: 2 },
      { relationship: "Conflicting evidence", contributes: false, count: 1 },
   ]);
   assert.deepEqual(sourceRelationships(report, 1), []);
});

test("null source references are retained but never linked to a guessed card", () => {
   const report = readConfidenceReport(claim(payload({ source_attribution: [contributing(null), contributing(2)] })), normalized);
   assert.equal(report.attribution[0].displayIndex, null);
   assert.deepEqual(sourceRelationships(report, 0), []);
});

test("historical and malformed attribution retain only valid aggregate criteria", () => {
   for (const source_attribution of [
      null, [], [contributing(1)], [contributing(1), contributing(99)],
      [contributing(1), contributing(2, 90)], [contributing(1), { ...contributing(2), relationship: "Conflicting evidence" }],
      [contributing(1), { ...contributing(2), extra: "private" }],
   ]) {
      const report = readConfidenceReport(claim(payload({ source_attribution })), normalized);
      assert.equal(report.attribution, null);
      assert.equal(report.averageEvidenceQuality, 83);
      assert.deepEqual(sourceRelationships(report, 0), []);
   }
});

test("legacy cards cannot receive a persisted attribution label", () => {
   const sources = normalizeReportSources(["https://example.org/a", card("https://example.org/b")]);
   const report = readConfidenceReport(claim(payload({ source_attribution: [contributing(0), contributing(1)] })), sources);
   assert.equal(report.attribution, null);
});

test("report is bound to the stored AI score and verdict, not human verdict", () => {
   assert.ok(readConfidenceReport(claim(payload(), { final_verdict: "FAKE" }), normalized, "COMPLETED"));
   assert.equal(readConfidenceReport(claim(payload(), { consensus_score: 92 }), normalized), null);
   assert.equal(readConfidenceReport(claim(payload(), { ai_verdict: "FAKE" }), normalized), null);
   assert.equal(readConfidenceReport(claim(payload(), { consensus_score: null }), normalized), null);
   for (const state of ["PENDING", "RUNNING", "FAILED", "CANCELLED", "ABSTAINED"]) {
      assert.equal(readConfidenceReport(claim(), normalized, state), null);
   }
});

test("special assessments do not invent measurements", () => {
   for (const [verdict, scope, row] of [
      ["UNVERIFIED", "claim", criterion("sufficiency", "Evidence sufficiency", "Inconclusive")],
      ["MISLEADING", "image", criterion("image", "Image analysis", "AI-generation indicators")],
      ["SATIRE", "claim", criterion("context", "Satire origin", "Identified")],
      ["FACT", "claim", criterion("assessment", "Available evidence", "Limited breakdown")],
   ]) {
      const raw = payload({ scope, criteria: [row], assessment_verdict: verdict,
         contributing_source_count: null, average_evidence_quality: null, source_attribution: null });
      const report = readConfidenceReport(claim(raw, { ai_verdict: verdict }), normalized);
      assert.ok(report);
      assert.equal(report.attribution, null);
      assert.equal(report.contributingSourceCount, null);
      assert.equal(readConfidenceReport(claim({ ...raw, contributing_source_count: 1 }, { ai_verdict: verdict }), normalized), null);
   }
});

test("contextual source attribution is tied to the validated verdict", () => {
   const raw = payload({
      assessment_verdict: "MISLEADING", criteria: [...criteria.slice(0, 2), criterion("context", "Claim context", "Established")],
      source_attribution: [contributing(1), contributing(2)].map((r) => ({ ...r, relationship: "Establishes context" })),
   });
   assert.ok(readConfidenceReport(claim(raw, { ai_verdict: "MISLEADING" }), normalized).attribution);
});

test("zero contributors are distinct from missing aggregate measurements", () => {
   const raw = payload({
      criteria: [criterion("sources", "Source corroboration", "Insufficient"),
         criterion("quality", "Evidence quality", "Insufficient"), criterion("consistency", "Evidence consistency", "Not established")],
      contributing_source_count: 0, average_evidence_quality: null, source_attribution: [],
   });
   const report = readConfidenceReport(claim(raw), normalized);
   assert.equal(report.contributingSourceCount, 0);
   assert.deepEqual(report.attribution, []);
   assert.equal(formatQuality(null), "Not available");
   assert.equal(formatQuality(83), "83%");
});

test("malformed report measurements and private fields fail closed", () => {
   for (const raw of [null, {}, payload({ contributing_source_count: -1 }), payload({ average_evidence_quality: null }),
      payload({ average_evidence_quality: 101 }), payload({ confidence_score: "93" }), payload({ base_score: 96 })]) {
      assert.equal(readConfidenceReport(claim(raw), normalized), null);
   }
});


test("source URLs containing ASCII control characters are rejected", () => {
   for (const code of [...Array.from({ length: 32 }, (_, index) => index), 127]) {
      const url = "https://example.org/a" + String.fromCharCode(code) + "b";
      const value = normalizeReportSources([card(url)]);
      assert.equal(value.sources[0].url, null, "Control character " + code);
   }
   const valid = normalizeReportSources([card("https://example.org/a-b?x=1")]);
   assert.equal(valid.sources[0].url, "https://example.org/a-b?x=1");
});


test("contributing cards precede conflicting and other cards with contiguous numbering", () => {
   const original = normalizeReportSources(["a", "b", "c", "d", "e", "f"].map((id) => card("https://example.org/" + id, id)));
   const report = readConfidenceReport(claim(payload({
      criteria: [...criteria.slice(0, 2), criterion("consistency", "Evidence consistency", "Strong conflict")],
      confidence_score: 75,
      source_attribution: [contributing(4), contributing(2),
         { source_index: 1, quality: 90, relationship: "Conflicting evidence", contributes: false, conflict: "Strong" }],
   }), { consensus_score: 75 }), original);
   const ordered = prioritizeReportSources(original.sources, report);
   assert.deepEqual(ordered.sources.map((source) => source.title), ["c", "e", "b", "a", "d", "f"]);
   assert.deepEqual(ordered.groups.map(({ key, start, count }) => [key, start, count]),
      [["contributing", 0, 2], ["conflicting", 2, 1], ["other", 3, 3]]);
   assert.deepEqual(ordered.report.attribution.map((row) => row.displayIndex), [0, 1, 2]);
   assert.equal(sourceCardId(ordered.report.attribution[2].displayIndex), "ai-report-source-2");
   assert.equal(sourceRelationships(ordered.report, 2)[0].relationship, "Conflicting evidence");
   assert.equal(ordered.report.score, 75);
   assert.deepEqual(original.sources.map((source) => source.title), ["a", "b", "c", "d", "e", "f"]);
   assert.deepEqual(report.attribution.map((row) => row.displayIndex), [4, 2, 1]);
});

test("shared source card is counted once in the display and retains both relationships", () => {
   const original = normalizeReportSources([
      card("https://example.org/a", "a"), card("https://example.org/b", "b"), card("https://example.org/b", "b"),
   ]);
   const report = readConfidenceReport(claim(payload({
      criteria: [...criteria.slice(0, 2), criterion("consistency", "Evidence consistency", "Strong conflict")],
      confidence_score: 75,
      source_attribution: [contributing(1), contributing(2),
         { source_index: 2, quality: 90, relationship: "Conflicting evidence", contributes: false, conflict: "Strong" }],
   }), { consensus_score: 75 }), original);
   const ordered = prioritizeReportSources(original.sources, report);
   assert.deepEqual(ordered.sources.map((source) => source.title), ["b", "a"]);
   assert.deepEqual(ordered.groups.map(({ key }) => key), ["contributing", "other"]);
   assert.equal(ordered.report.contributingSourceCount, 2);
   assert.deepEqual(ordered.report.attribution.map((row) => row.displayIndex), [0, 0, 0]);
   assert.equal(sourceRelationships(ordered.report, 0).length, 2);
   assert.equal(sourceRelationships(ordered.report, 0)[0].count, 2);
});

test("unlinked contributors remain visible but never get a guessed source number", () => {
   const original = normalizeReportSources([card("https://example.org/a", "a"), card("https://example.org/b", "b")]);
   const report = readConfidenceReport(claim(payload({ source_attribution: [contributing(null), contributing(1)] })), original);
   const ordered = prioritizeReportSources(original.sources, report);
   assert.deepEqual(ordered.sources.map((source) => source.title), ["b", "a"]);
   assert.deepEqual(ordered.report.attribution.map((row) => row.displayIndex), [0, null]);
   assert.equal(ordered.report.contributingSourceCount, 2);
   assert.deepEqual(sourceRelationships(ordered.report, 1), []);
});

test("historical, invalid and entirely unlinked attribution preserve original order and no headings", () => {
   for (const raw of [null, payload({ source_attribution: null }), payload({ source_attribution: [contributing(999), contributing(1)] }),
      payload({ source_attribution: [contributing(null), contributing(null)] })]) {
      const report = readConfidenceReport(claim(raw), normalized);
      const ordered = prioritizeReportSources(normalized.sources, report);
      assert.equal(ordered.sources, normalized.sources);
      assert.equal(ordered.report, report);
      assert.deepEqual(ordered.groups, [{ key: "all", title: null, start: 0, count: 2 }]);
   }
   assert.deepEqual(prioritizeReportSources([], null).groups, []);
});

test("conflict-only report places opposing evidence first without inventing contributors", () => {
   const original = normalizeReportSources([card("https://example.org/a", "a"), card("https://example.org/b", "b")]);
   const raw = payload({
      criteria: [criterion("sources", "Source corroboration", "Insufficient"),
         criterion("quality", "Evidence quality", "Insufficient"), criterion("consistency", "Evidence consistency", "Strong conflict")],
      confidence_score: 60, contributing_source_count: 0, average_evidence_quality: null,
      source_attribution: [{ source_index: 1, quality: 90, relationship: "Conflicting evidence", contributes: false, conflict: "Strong" }],
   });
   const report = readConfidenceReport(claim(raw, { consensus_score: 60 }), original);
   const ordered = prioritizeReportSources(original.sources, report);
   assert.deepEqual(ordered.groups.map(({ key }) => key), ["conflicting", "other"]);
   assert.equal(ordered.report.attribution[0].displayIndex, 0);
   assert.equal(ordered.report.contributingSourceCount, 0);
});
