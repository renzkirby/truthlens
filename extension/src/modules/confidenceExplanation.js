// Keep this self-contained extension copy in sync with the Verify Page.
// The parity test checks both implementations; no external build dependency.
// Public confidence explanation only. Never display an internal confidence trace.
const CRITERIA = {
   sources: { icon: "layers", titles: ["Source corroboration"], statuses: ["Insufficient", "Limited", "Corroborated"] },
   quality: { icon: "target", titles: ["Evidence quality"], statuses: ["Insufficient", "Limited", "Moderate", "Strong", "Very strong"] },
   consistency: { icon: "list-checks", titles: ["Evidence consistency"], statuses: ["Strong conflict", "Some conflict", "No major conflict found", "Not established"] },
   context: { icon: "book-open", titles: ["Claim context", "Satire origin"], statuses: ["Established", "Not established", "Identified"] },
   sufficiency: { icon: "search", titles: ["Evidence sufficiency"], statuses: ["Inconclusive"] },
   image: { icon: "image", titles: ["Image analysis"], statuses: ["AI-generation indicators"] },
   assessment: { icon: "file-text", titles: ["Available evidence"], statuses: ["Limited breakdown"] },
};

const POSITIVE = new Set(["Corroborated", "Strong", "Very strong", "No major conflict found", "Established", "Identified"]);
const CAUTION = new Set(["Insufficient", "Limited", "Moderate", "Some conflict", "Not established", "Inconclusive"]);

function hasExactKeys(value, keys) {
   return value !== null && typeof value === "object" && !Array.isArray(value) &&
      Object.keys(value).length === keys.length &&
      keys.every((key) => Object.hasOwn(value, key));
}

function isShortText(value, maxLength) {
   return typeof value === "string" && value.trim().length > 0 && value.length <= maxLength;
}

export function readConfidenceScore(value) {
   if (typeof value !== "number" && (typeof value !== "string" || !value.trim())) return null;
   const score = Number(value);
   return Number.isFinite(score) && score >= 0 && score <= 100 ? score : null;
}

export function getConfidenceLevel(score) {
   if (score >= 80) return "High";
   if (score >= 60) return "Moderate";
   return "Low";
}

export function readConfidenceExplanation(value, verdict) {
   if (!hasExactKeys(value, ["scope", "criteria", "limitation", "caveat"]) ||
       !["claim", "image"].includes(value.scope) ||
       !Array.isArray(value.criteria) || value.criteria.length < 1 || value.criteria.length > 3 ||
       !isShortText(value.limitation, 1600) || !isShortText(value.caveat, 500)) return null;

   const criteria = [];
   const seen = new Set();
   for (const criterion of value.criteria) {
      if (!hasExactKeys(criterion, ["key", "title", "status", "description"]) ||
          typeof criterion.key !== "string" || !Object.hasOwn(CRITERIA, criterion.key) ||
          seen.has(criterion.key)) return null;
      const config = CRITERIA[criterion.key];
      if (!config.titles.includes(criterion.title) || !config.statuses.includes(criterion.status) ||
          !isShortText(criterion.description, 1200)) return null;
      seen.add(criterion.key);
      criteria.push({
         key: criterion.key, title: criterion.title, status: criterion.status,
         description: criterion.description, icon: config.icon,
         tone: criterion.status === "Strong conflict" ? "critical" :
            CAUTION.has(criterion.status) ? "warning" :
            POSITIVE.has(criterion.status) ? "success" : "neutral",
      });
   }

   // Match the server's supported public criterion combinations to the result.
   const keys = criteria.map(({ key }) => key).join(",");
   if (value.scope === "image") {
      if (verdict !== "MISLEADING" || keys !== "image") return null;
   } else if (verdict === "UNVERIFIED") {
      if (keys !== "sufficiency") return null;
   } else if (verdict === "FACT" || verdict === "FAKE") {
      if (!["sources,quality,consistency", "assessment"].includes(keys)) return null;
   } else if (verdict === "MISLEADING" || verdict === "SATIRE") {
      const allowed = verdict === "SATIRE" ?
         ["sources,quality,context", "context", "assessment"] : ["sources,quality,context", "assessment"];
      if (!allowed.includes(keys)) return null;
      const contextual = criteria.find(({ key }) => key === "context");
      if (contextual && contextual.title !== (verdict === "SATIRE" ? "Satire origin" : "Claim context")) return null;
   } else {
      return null;
   }

   return { scope: value.scope, criteria, limitation: value.limitation, caveat: value.caveat };
}

export function getConfidenceExplanation(result, displayedVerdict) {
   if (!result || result.final_verdict ||
       (result.resolution_source && !["AI", "COMMUNITY_THREAD"].includes(result.resolution_source)) ||
       ["PENDING", "RUNNING", "CANCELLED", "FAILED", "ABSTAINED"].includes(result.run_status) ||
       readConfidenceScore(result.confidence_score) === null) return null;
   const aiVerdict = result.ai_verdict || result.verdict;
   if (aiVerdict !== displayedVerdict ||
       (result.verdict && result.verdict !== aiVerdict)) return null;
   return readConfidenceExplanation(result.confidence_explanation, displayedVerdict);
}

export function getLegacyConfidenceContext(context, score) {
   if (typeof context === "string" && context.trim()) return context;
   if (score >= 80) return "High confidence based on the available evidence.";
   if (score >= 60) return "Moderate confidence based on the available evidence.";
   return "Low confidence — human review recommended.";
}
