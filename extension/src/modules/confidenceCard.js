import {
   getConfidenceExplanation,
   getLegacyConfidenceContext,
   readConfidenceScore,
} from "./confidenceExplanation.js";
import { getConfidenceLevel } from "./verdictPresentation.js";

const FACTUAL_VERDICTS = new Set(["FACT", "FAKE", "MISLEADING", "SATIRE", "UNVERIFIED"]);
const NON_RESULT_STATUSES = new Set(["PENDING", "RUNNING", "FAILED", "CANCELLED", "ABSTAINED"]);

function escapeHtml(value) {
   const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
   return String(value ?? "").replace(/[&<>"']/g, (character) => entities[character]);
}

// Icons are trusted, locally pre-rendered SVGs, never supplied by the API.
export function renderConfidenceCard(result, displayedVerdict, icons = {}) {
   if (!result || !FACTUAL_VERDICTS.has(displayedVerdict) ||
       result.final_verdict ||
       (result.resolution_source && !["AI", "COMMUNITY_THREAD"].includes(result.resolution_source)) ||
       NON_RESULT_STATUSES.has(result.run_status)) return "";

   const score = readConfidenceScore(result.confidence_score);
   if (score === null) {
      return `
         <section class="truthlens-confidence-na" aria-label="AI confidence unavailable">
            <span class="truthlens-confidence-na-icon" aria-hidden="true">${icons.help || ""}</span>
            <div>
               <strong>AI confidence unavailable</strong>
               <p>No automated confidence score is available for this result.</p>
            </div>
         </section>`;
   }

   const explanation = getConfidenceExplanation(result, displayedVerdict);
   const image = explanation?.scope === "image";
   const label = image ? "Image analysis confidence" : "AI confidence";
   const roundedScore = Math.round(score);
   const description = explanation ? explanation.caveat : getLegacyConfidenceContext(result.score_context, score);

   const disclosure = explanation ? `
      <details class="truthlens-confidence-explanation">
         <summary class="truthlens-confidence-toggle">
            <span class="truthlens-confidence-toggle-icon" aria-hidden="true">${icons.info || ""}</span>
            <span>Why this confidence score?</span>
            <span class="truthlens-confidence-chevron" aria-hidden="true">${icons.chevron || ""}</span>
         </summary>
         <div class="truthlens-confidence-breakdown">
            <ul class="truthlens-confidence-criteria">
               ${explanation.criteria.map((criterion) => `
                  <li class="truthlens-confidence-criterion">
                     <span class="truthlens-confidence-criterion-icon" aria-hidden="true">${icons[criterion.icon] || ""}</span>
                     <div class="truthlens-confidence-criterion-copy">
                        <strong>${escapeHtml(criterion.title)}</strong>
                        <span class="truthlens-confidence-status truthlens-confidence-status--${criterion.tone}">${escapeHtml(criterion.status)}</span>
                        <p>${escapeHtml(criterion.description)}</p>
                     </div>
                  </li>`).join("")}
            </ul>
            <div class="truthlens-confidence-limitation">
               <span aria-hidden="true">${icons.info || ""}</span>
               <div><strong>Why not higher?</strong><p>${escapeHtml(explanation.limitation)}</p></div>
            </div>
         </div>
      </details>` : "";

   return `
      <section class="truthlens-confidence-container" aria-label="${label}">
         <div class="truthlens-confidence-header">
            <div class="truthlens-confidence-title"><span aria-hidden="true">${image ? icons.image || "" : icons.activity || ""}</span> ${label.toUpperCase()}</div>
            <span class="truthlens-confidence-level">${getConfidenceLevel(score)}</span>
            <div class="truthlens-confidence-value">${roundedScore}%</div>
         </div>
         <div class="truthlens-confidence-bar" role="meter" aria-label="${label}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${roundedScore}">
            <div class="truthlens-confidence-fill" style="width: ${score}%;"></div>
         </div>
         <div class="truthlens-score-context">${escapeHtml(description)}</div>
         ${disclosure}
      </section>`;
}
