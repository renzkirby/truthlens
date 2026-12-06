import Icons from "../Icons.jsx";
import { getConfidenceLevel } from "./confidenceExplanation.js";
import { formatQuality, sourceCardId } from "./confidenceReport.js";

const WHY_IT_MATTERS = {
   sources: "Corroboration across distinct sources can strengthen a conclusion. Different sources may still rely on the same original information, so distinct does not mean independent.",
   quality: "Evidence should address the specific claim, not simply discuss the same topic. Stronger relevance and directness can permit greater confidence.",
   consistency: "Contradictory evidence increases uncertainty. Even when several sources support a conclusion, meaningful opposing evidence can limit confidence.",
   context: "Context can change the meaning of otherwise genuine information. Evidence about origin or missing details helps distinguish the intended conclusion from other possibilities.",
   sufficiency: "An unverified claim is not necessarily false. More relevant and direct evidence may be needed to reach a conclusion.",
   image: "Image detection examines signs associated with AI-generated imagery. It does not verify the factual claims made about the image.",
   assessment: "Not every analysis has recorded detailed evidence measurements. The available explanation should not be treated as a complete evidence assessment.",
};

function SourceReferences({ rows, sources, title, emptyMessage }) {
   if (rows === null) return <p className="report-confidence-note">Individual source references are unavailable for this analysis.</p>;
   if (!rows.length) return emptyMessage ? <p className="report-confidence-note">{emptyMessage}</p> : null;

   const focusSource = (index) => {
      const target = document.getElementById(sourceCardId(index));
      if (!target) return;
      target.focus({ preventScroll: true });
      target.scrollIntoView({
         block: "center",
         behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      });
   };

   return (
      <div className="report-confidence-references">
         <h4>{title}</h4>
         <ul>
            {rows.map((row, index) => {
               const source = row.displayIndex === null ? null : sources[row.displayIndex];
               const number = source ? String(row.displayIndex + 1).padStart(2, "0") : null;
               return (
                  <li key={index} className="report-confidence-reference">
                     <span className="report-confidence-reference-number" aria-hidden="true">{number || "—"}</span>
                     <div className="report-confidence-reference-copy">
                        <strong>{source?.title || "Source link unavailable in this report"}</strong>
                        {source && <span className="report-confidence-note">{source.domain}</span>}
                        <span className={row.contributes ? "report-confidence-status--success" : "report-confidence-status--warning"}>
                           {row.relationship}{row.conflict ? " · " + row.conflict.toLowerCase() + " conflict" : ""}
                        </span>
                        <span className="report-confidence-note">Representative evidence quality: {formatQuality(row.quality)}</span>
                        {source && (
                           <button type="button" className="report-confidence-source-action"
                              onClick={() => focusSource(row.displayIndex)}
                              aria-label={"View source " + number + " in report: " + source.title}>
                              View source {number} in report <Icons name="arrow-down" size={14} />
                           </button>
                        )}
                     </div>
                  </li>
               );
            })}
         </ul>
      </div>
   );
}

function Methodology({ report }) {
   const isImage = report.scope === "image";
   return (
      <details className="report-confidence-methodology">
         <summary>
            <span><Icons name="book-open" size={17} /> How does TruthLens determine confidence?</span>
            <span className="report-confidence-chevron" aria-hidden="true"><Icons name="chevron-down" size={16} /></span>
         </summary>
         <div className="report-confidence-methodology-content">
            {isImage ? (
               <p>Image analysis estimates signs consistent with AI-generated imagery. Its score is not a factual claim confidence score, and detection is not definitive proof of origin.</p>
            ) : (
               <>
                  <p>For evidence-based assessments, TruthLens considers qualifying evidence relevant to the claim, how directly it addresses the claim, and how many distinct sources contribute. Relevant contradictions or an incomplete contextual basis may limit the confidence that can be shown.</p>
                  <p>Evidence quality uses the lower of the relevance and directness assessments for an evidence record. The strongest qualifying record from each contributing source identity is used for the average. Multiple records from one identity do not increase the source count.</p>
                  <p>These factors are not weighted percentages added together. They establish limits on the automated assessment, which may itself be less certain. Special cases, such as satire identification or insufficient evidence, use the applicable information rather than inventing missing measurements.</p>
               </>
            )}
            <h4>Understanding confidence levels</h4>
            <dl className="report-confidence-bands">
               <div><dt>High</dt><dd>80% and above</dd></div>
               <div><dt>Moderate</dt><dd>60% to below 80%</dd></div>
               <div><dt>Low</dt><dd>Below 60%</dd></div>
            </dl>
            <p className="report-confidence-note">These are display categories, not probabilities of factual accuracy.</p>
         </div>
      </details>
   );
}

export default function ConfidenceAnalysis({ report, sources }) {
   const label = report.scope === "image" ? "Image analysis confidence" : "Overall AI confidence";
   const contributors = report.attribution?.filter((row) => row.contributes) ?? null;
   const conflicts = report.attribution?.filter((row) => !row.contributes) ?? null;

   return (
      <section className="deep-analysis-section report-confidence" aria-labelledby="confidence-analysis-heading">
         <div className="deep-analysis-section-heading">
            <div>
               <h2 id="confidence-analysis-heading">Confidence analysis</h2>
               <p>Understand the factors behind the automated assessment, separate from any human or published verdict.</p>
            </div>
         </div>
         <div className="report-confidence-overview">
            <div className="report-confidence-overview-heading">
               <span><Icons name={report.scope === "image" ? "image" : "activity"} size={19} /> {label}</span>
               <div className="report-confidence-score">
                  <span>{getConfidenceLevel(report.score)} confidence</span>
                  <strong>{Math.round(report.score)}%</strong>
               </div>
            </div>
            <div className="deep-analysis-confidence-track" role="meter" aria-label={label}
               aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(report.score)}>
               <span style={{ width: report.score + "%" }} />
            </div>
            <p>{report.caveat}</p>
         </div>

         <div className="report-confidence-factors">
            <h3>Factors influencing confidence</h3>
            {report.criteria.map((criterion) => (
               <section className="report-confidence-factor" key={criterion.key}>
                  <div className="report-confidence-factor-heading">
                     <span className="report-confidence-factor-icon" aria-hidden="true"><Icons name={criterion.icon} size={20} /></span>
                     <div>
                        <h4>{criterion.title}</h4>
                        <span className={"report-confidence-status--" + criterion.tone}>{criterion.status}</span>
                     </div>
                     {criterion.key === "sources" && (
                        <strong className="report-confidence-metric">{report.contributingSourceCount} distinct {report.contributingSourceCount === 1 ? "source" : "sources"}</strong>
                     )}
                     {criterion.key === "quality" && report.averageEvidenceQuality !== null && (
                        <strong className="report-confidence-metric">{formatQuality(report.averageEvidenceQuality)}</strong>
                     )}
                  </div>
                  {criterion.key === "quality" && report.averageEvidenceQuality !== null && (
                     <div className="report-confidence-quality">
                        <span>Average assessed evidence quality</span>
                        <div className="deep-analysis-confidence-track" role="meter" aria-label="Average assessed evidence quality"
                           aria-valuemin={0} aria-valuemax={100} aria-valuenow={report.averageEvidenceQuality}>
                           <span style={{ width: report.averageEvidenceQuality + "%" }} />
                        </div>
                     </div>
                  )}
                  <p>{criterion.description}</p>
                  {criterion.key === "sources" && (
                     <>
                        <SourceReferences rows={contributors} sources={sources} title="Contributing sources"
                           emptyMessage="No qualifying contributing sources were recorded." />
                        {contributors?.length > 0 && <p className="report-confidence-note">One entry represents one counted source identity. Several entries may refer to the same displayed link. A source card may summarize different evidence from the exact representative record.</p>}
                     </>
                  )}
                  {criterion.key === "quality" && (
                     <dl className="report-confidence-definitions">
                        <div><dt>Relevance</dt><dd>How closely the evidence relates to the specific claim.</dd></div>
                        <div><dt>Directness</dt><dd>How directly the evidence establishes or contradicts the claim.</dd></div>
                     </dl>
                  )}
                  {criterion.key === "consistency" && (
                     <SourceReferences rows={conflicts} sources={sources} title="Conflicting evidence" />
                  )}
                  <div className="report-confidence-why">
                     <strong>Why this matters</strong>
                     <p>{WHY_IT_MATTERS[criterion.key]}</p>
                  </div>
               </section>
            ))}
         </div>

         <div className="report-confidence-limitation">
            <span aria-hidden="true"><Icons name="info" size={20} /></span>
            <div><h3>What limits this confidence score?</h3><p>{report.limitation}</p></div>
         </div>
         <Methodology report={report} />
      </section>
   );
}
