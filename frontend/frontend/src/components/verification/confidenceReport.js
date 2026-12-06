import { readConfidenceExplanation, readConfidenceScore } from "./confidenceExplanation.js";

const RELATIONSHIPS = {
   FACT: "Supports the claim",
   FAKE: "Contradicts the claim",
   MISLEADING: "Establishes context",
   SATIRE: "Identifies satire origin",
};

function exactKeys(value, keys) {
   return value !== null && typeof value === "object" && !Array.isArray(value) &&
      Object.keys(value).length === keys.length && keys.every((key) => Object.hasOwn(value, key));
}

function safeUrl(value) {
   if (typeof value !== "string" || !value.trim()) return null;
   const raw = value.trim();
   if (raw.length > 2000) return null;
   // Reject ASCII control characters before URL parsing can normalize them.
   for (let index = 0; index < raw.length; index += 1) {
      const code = raw.charCodeAt(index);
      if (code <= 31 || code === 127) return null;
   }
   try {
      const url = new URL(raw);
      if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) return null;
      return url.toString();
   } catch {
      return null;
   }
}

export function normalizeReportSources(rawSources) {
   const sources = [];
   const byOriginalIndex = new Map();
   const byKey = new Map();
   if (!Array.isArray(rawSources)) return { sources, byOriginalIndex };

   rawSources.forEach((raw, originalIndex) => {
      const legacy = typeof raw === "string";
      const rawUrl = legacy ? raw : raw?.url;
      const url = safeUrl(rawUrl);
      const title = !legacy && typeof raw?.title === "string" ? raw.title.trim() : "";
      const snippet = !legacy && typeof raw?.snippet === "string" ? raw.snippet.trim() : "";
      const domain = url ? new URL(url).hostname.replace(/^www\./i, "") : "Link unavailable";
      const displayTitle = title || (url ? domain : "Source details unavailable");
      const provenance = !legacy && raw?.provenance === "PERSISTED_EVIDENCE" ? "PERSISTED_EVIDENCE" : null;
      // Only deduplicate exact raw links within the same provenance. Do not
      // conflate case-sensitive paths, fragments, or legacy vs persisted cards.
      const key = JSON.stringify(url
         ? [provenance, rawUrl.trim()]
         : [provenance, displayTitle, snippet, typeof rawUrl === "string" ? rawUrl : ""]);
      let displayIndex = byKey.get(key);
      if (displayIndex === undefined) {
         displayIndex = sources.length;
         byKey.set(key, displayIndex);
         sources.push({ url, title: displayTitle, snippet, domain, provenance });
      }
      byOriginalIndex.set(originalIndex, displayIndex);
   });
   return { sources, byOriginalIndex };
}

function measuredPercentage(value) {
   return typeof value === "number" && Number.isFinite(value) && value >= 50 && value <= 100;
}

function readAttribution(rows, report, normalized, verdict) {
   if (!Array.isArray(rows) || rows.length > 256 || report.contributingSourceCount === null) return null;
   const parsed = [];
   for (const row of rows) {
      if (!exactKeys(row, ["source_index", "relationship", "contributes", "quality", "conflict"]) ||
          typeof row.contributes !== "boolean" || !measuredPercentage(row.quality)) return null;
      if (row.contributes) {
         if (row.relationship !== RELATIONSHIPS[verdict] || row.conflict !== null) return null;
      } else {
         if (!["FACT", "FAKE"].includes(verdict) || row.relationship !== "Conflicting evidence" ||
             row.quality < 60 || row.conflict !== (row.quality >= 80 ? "Strong" : "Moderate")) return null;
      }
      let displayIndex = null;
      if (row.source_index !== null) {
         if (!Number.isSafeInteger(row.source_index) || row.source_index < 0 ||
             !normalized.byOriginalIndex.has(row.source_index)) return null;
         const index = normalized.byOriginalIndex.get(row.source_index);
         const source = normalized.sources[index];
         if (source?.provenance === "PERSISTED_EVIDENCE" && source.url) displayIndex = index;
         else return null;
      }
      parsed.push({
         displayIndex, relationship: row.relationship, contributes: row.contributes,
         quality: row.quality, conflict: row.conflict,
      });
   }

   const contributors = parsed.filter((row) => row.contributes);
   if (contributors.length !== report.contributingSourceCount) return null;
   const average = contributors.length
      ? contributors.reduce((sum, row) => sum + row.quality, 0) / contributors.length : null;
   if ((average === null) !== (report.averageEvidenceQuality === null) ||
       (average !== null && Math.abs(average - report.averageEvidenceQuality) > 1e-8)) return null;
   const consistency = report.criteria.find((criterion) => criterion.key === "consistency");
   const conflictStatus = parsed.some((row) => row.conflict === "Strong") ? "Strong conflict"
      : parsed.some((row) => row.conflict === "Moderate") ? "Some conflict"
      : contributors.length ? "No major conflict found" : "Not established";
   if (consistency && consistency.status !== conflictStatus) return null;
   return parsed;
}

export function readConfidenceReport(claim, normalized, runStatus) {
   if (!claim || ["PENDING", "RUNNING", "FAILED", "CANCELLED", "ABSTAINED"].includes(runStatus)) return null;
   const raw = claim.confidence_analysis;
   const verdict = claim.ai_verdict;
   const score = readConfidenceScore(claim.consensus_score);
   if (!exactKeys(raw, ["scope", "criteria", "limitation", "caveat", "assessment_verdict",
      "confidence_score", "contributing_source_count", "average_evidence_quality", "source_attribution"]) ||
       raw.assessment_verdict !== verdict || score === null ||
       typeof raw.confidence_score !== "number" || raw.confidence_score !== score) return null;
   const explanation = readConfidenceExplanation({
      scope: raw.scope, criteria: raw.criteria, limitation: raw.limitation, caveat: raw.caveat,
   }, verdict);
   if (!explanation) return null;

   const measured = explanation.criteria.some((criterion) => criterion.key === "sources");
   const count = raw.contributing_source_count;
   const quality = raw.average_evidence_quality;
   if (measured) {
      if (!Number.isSafeInteger(count) || count < 0 || count > 1000000 ||
          (count === 0 ? quality !== null : !measuredPercentage(quality))) return null;
      const sourceStatus = explanation.criteria.find((criterion) => criterion.key === "sources").status;
      if (sourceStatus !== (count === 0 ? "Insufficient" : count === 1 ? "Limited" : "Corroborated")) return null;
   } else if (count !== null || quality !== null || raw.source_attribution !== null) {
      return null;
   }
   const report = {
      ...explanation, score, assessmentVerdict: verdict,
      contributingSourceCount: count, averageEvidenceQuality: quality,
   };
   // Invalid optional attribution cannot manufacture labels; retain valid aggregate explanation.
   return { ...report, attribution: readAttribution(raw.source_attribution, report, normalized, verdict) };
}

// Presentation-only order. The report has already been validated against the
// original source array; remap its display indices, never the saved API data.
export function prioritizeReportSources(sources, report) {
   const contributors = new Set();
   const conflicts = new Set();
   for (const row of report?.attribution || []) {
      if (row.displayIndex === null) continue;
      (row.contributes ? contributors : conflicts).add(row.displayIndex);
   }

   const buckets = { contributing: [], conflicting: [], other: [] };
   sources.forEach((source, index) => {
      const group = contributors.has(index) ? "contributing"
         : conflicts.has(index) ? "conflicting" : "other";
      buckets[group].push({ source, index });
   });

   // A historical or entirely unlinked report should look as it did before.
   if (!buckets.contributing.length && !buckets.conflicting.length) {
      return {
         sources, report,
         groups: sources.length ? [{ key: "all", title: null, start: 0, count: sources.length }] : [],
      };
   }

   const ordered = [];
   const groups = [];
   const newIndex = new Map();
   for (const [key, title] of [
      ["contributing", "Contributing sources"],
      ["conflicting", "Conflicting sources"],
      ["other", "Other sources"],
   ]) {
      const entries = buckets[key];
      if (!entries.length) continue;
      groups.push({ key, title, start: ordered.length, count: entries.length });
      for (const { source, index } of entries) {
         newIndex.set(index, ordered.length);
         ordered.push(source);
      }
   }

   const attribution = report.attribution.map((row) => ({
      ...row,
      displayIndex: row.displayIndex === null ? null : newIndex.get(row.displayIndex) ?? null,
   }));
   // Keep the reference lists in the same order as the numbered source cards.
   // Unlinked evidence stays visible after the linked entries.
   attribution.sort((a, b) => (a.displayIndex ?? Infinity) - (b.displayIndex ?? Infinity));
   return { sources: ordered, report: { ...report, attribution }, groups };
}

export function sourceRelationships(report, displayIndex) {
   const rows = report?.attribution?.filter((row) => row.displayIndex === displayIndex) || [];
   const labels = new Map();
   for (const row of rows) {
      const key = row.relationship;
      if (!labels.has(key)) labels.set(key, { relationship: key, contributes: row.contributes, count: 0 });
      labels.get(key).count += 1;
   }
   return [...labels.values()];
}

export function sourceCardId(index) {
   return "ai-report-source-" + index;
}

export function formatQuality(value) {
   return Number.isFinite(value) ? new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value) + "%" : "Not available";
}
