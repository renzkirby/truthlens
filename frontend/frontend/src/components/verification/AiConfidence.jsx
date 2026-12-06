import Icons from "../Icons.jsx";
import {
   readConfidenceScore,
   getConfidenceLevel,
   getLegacyConfidenceContext,
} from "./confidenceExplanation.js";

export default function AiConfidence({ value, context, explanation }) {
   const score = readConfidenceScore(value);
   if (score === null) {
      return (
         <section className="result-confidence-na" aria-label="AI confidence unavailable">
            <span aria-hidden="true"><Icons name="help-circle" size={17} /></span>
            <div>
               <strong>AI confidence unavailable</strong>
               <p>No automated confidence score is available for this result.</p>
            </div>
         </section>
      );
   }

   const roundedValue = Math.round(score);
   const isImage = explanation?.scope === "image";
   const label = isImage ? "Image analysis confidence" : "AI confidence";

   return (
      <section className="ai-confidence" aria-label={label}>
         <div className="ai-confidence-heading">
            <span className="ai-confidence-title">
               <span aria-hidden="true"><Icons name={isImage ? "image" : "activity"} size={14} /></span>
               {label.toUpperCase()}
            </span>
            <span className="ai-confidence-level">{getConfidenceLevel(score)}</span>
            <strong>{roundedValue}%</strong>
         </div>
         <div
            className="ai-confidence-track"
            role="meter"
            aria-label={label}
            aria-valuemin="0"
            aria-valuemax="100"
            aria-valuenow={roundedValue}
         >
            <span className="ai-confidence-fill" style={{ width: `${score}%` }} />
         </div>
         {explanation ? (
            <>
               <p className="ai-confidence-intro">
                  {isImage
                     ? "This score reflects signs of AI-generated imagery, not the truth of a claim."
                     : "Confidence reflects the assessment of the available evidence, not a guarantee of accuracy."}
               </p>
               <details className="confidence-explanation">
                  <summary className="confidence-explanation-toggle">
                     <span className="confidence-explanation-toggle-icon" aria-hidden="true">
                        <Icons name="info" size={16} />
                     </span>
                     <span>Why this confidence score?</span>
                     <span className="confidence-explanation-chevron" aria-hidden="true">
                        <Icons name="chevron-down" size={16} />
                     </span>
                  </summary>
                  <div className="confidence-explanation-body">
                     <ul className="confidence-criteria">
                        {explanation.criteria.map((criterion) => (
                           <li className="confidence-criterion" key={criterion.key}>
                              <span className="confidence-criterion-icon" aria-hidden="true">
                                 <Icons name={criterion.icon} size={17} />
                              </span>
                              <div className="confidence-criterion-copy">
                                 <div className="confidence-criterion-heading">
                                    <strong>{criterion.title}</strong>
                                    <span className={`confidence-criterion-status confidence-criterion-status--${criterion.tone}`}>{criterion.status}</span>
                                 </div>
                                 <p>{criterion.description}</p>
                              </div>
                           </li>
                        ))}
                     </ul>
                     <div className="confidence-limitation">
                        <span aria-hidden="true"><Icons name="info" size={16} /></span>
                        <div>
                           <strong>Why not higher?</strong>
                           <p>{explanation.limitation}</p>
                        </div>
                     </div>
                     <p className="confidence-caveat">{explanation.caveat}</p>
                  </div>
               </details>
            </>
         ) : (
            <p>{getLegacyConfidenceContext(context, score)}</p>
         )}
      </section>
   );
}
