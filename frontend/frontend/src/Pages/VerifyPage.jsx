import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../hooks/useAuth";
import Icons from "../components/Icons.jsx";
import { VERDICT_CONFIG } from "../utils/constants";
import { userFacingErrorMessage } from "../utils/userFacingError";
import "./VerifyPage.css";

const POLL_INTERVAL_MS = 3000;
const MAX_POLLS = 60;
const CACHED_RESULT_COMPLETION_DELAY_MS = 500;
const IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"];
const DOCUMENT_EXTENSIONS = ["pdf", "docx", "txt"];
const VERIFICATION_PROGRESS_STEPS = [
   { step: 1, label: "Analyze" },
   { step: 2, label: "Find sources" },
   { step: 3, label: "Review" },
   { step: 4, label: "Finalize" },
];
const DEFAULT_VERIFICATION_PROGRESS = {
   phase: "UNDERSTAND",
   label: "Starting verification",
   step: 1,
   total_steps: 4,
};

const VERIFY_MODES = [
   { id: "url", label: "URL", icon: "link", group: "claim" },
   { id: "text", label: "Text", icon: "file-text", group: "claim" },
   { id: "image", label: "Image", icon: "image", group: "claim" },
   { id: "file", label: "Document", icon: "file", group: "claim" },
   { id: "deepfake", label: "AI Image Check", icon: "sparkles", group: "media" },
];

const normalizeResult = (payload, claimId) => ({
   ...payload,
   id: payload?.id || payload?.claim_id || claimId,
});

const isOutOfScopeAbstention = (result) =>
   result?.run_status === "ABSTAINED" && result?.abstention_reason === "OUT_OF_SCOPE";

const isInsufficientContextAbstention = (result) =>
   result?.run_status === "ABSTAINED" && result?.abstention_reason === "INSUFFICIENT_CONTEXT";

const isLifecycleOnlyResult = (result) =>
   result?.run_status === "CANCELLED" ||
   result?.run_status === "ABSTAINED" ||
   (result?.run_status === "COMPLETED" && result?.verdict === "PENDING");

const isResolvedMatch = (match) => Boolean(match?.verdict && match.verdict !== "PENDING");
const hasNumericValue = (value) =>
   value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));

const VERIFY_RESULT_PRESENTATION = {
   FACT: {
      className: "fact",
      label: "Fact",
      description: "Available evidence supports the claim.",
      icon: "check",
      iconSize: 24,
      iconStrokeWidth: 2.5,
      badgeIcon: "check-circle",
   },
   FAKE: {
      className: "fake",
      label: "Fake",
      description: "Available evidence contradicts the claim.",
      icon: "x",
      iconSize: 24,
      iconStrokeWidth: 2.5,
      badgeIcon: "x-circle",
   },
   MISLEADING: {
      className: "misleading",
      label: "Misleading",
      description: "Partly accurate, but important context is missing or distorted.",
      icon: "alert-triangle",
      iconSize: 16,
      iconStrokeWidth: 2,
      badgeIcon: "alert-triangle",
   },
   SATIRE: {
      className: "satire",
      label: "Satire",
      description: "Presented as satire or parody, not factual reporting.",
      icon: "sparkles",
      iconSize: 16,
      iconStrokeWidth: 2,
      badgeIcon: "sparkles",
   },
   UNVERIFIED: {
      className: "unverified",
      label: "Unverified",
      description: "Evidence is not enough to confirm or refute the claim.",
      icon: "help-circle",
      iconSize: 16,
      iconStrokeWidth: 2,
      badgeIcon: "help-circle",
   },
   OUT_OF_SCOPE: {
      className: "out-of-scope",
      label: "Out of Scope",
      description: "No sufficiently verifiable public factual claim was identified.",
      icon: "help-circle",
      iconSize: 16,
      iconStrokeWidth: 2,
      badgeIcon: "help-circle",
   },
};

const getVerifyResultPresentation = (verdict) =>
   VERIFY_RESULT_PRESENTATION[verdict] || VERIFY_RESULT_PRESENTATION.UNVERIFIED;

const getConfidenceLevel = (value) => {
   const numericValue = Number(value);
   if (!Number.isFinite(numericValue)) return "Unavailable";
   if (numericValue >= 80) return "High";
   if (numericValue >= 60) return "Moderate";
   return "Low";
};

const getAiReminderText = (hasSources) =>
   hasSources
      ? "AI can make mistakes. Check the cited sources before relying on this result."
      : "AI can make mistakes. Verify important information independently before relying on this result.";

const KNOWN_URL_THREAT_MESSAGE =
   "This URL was flagged for a known security threat and cannot be analyzed.";
const STANDALONE_TEXT_URL_MESSAGE =
   "URL detected. Please use URL Verification to analyze this webpage.";

const getErrorMessage = (error, fallback) =>
   userFacingErrorMessage(error, {
      fallback,
      validationMessage: "Check the submitted content and try again.",
      rateLimitMessage: "Too many verification requests were made in a short period. Wait a moment before trying again.",
      serviceMessage: "TruthLens analysis is temporarily unavailable. Try again shortly.",
   });

const getUrlErrorMessage = (error, fallback) => {
   const safetyStatus = error?.url_safety?.status;
   if (safetyStatus === "UNSAFE" || safetyStatus === "KNOWN_THREAT") {
      return KNOWN_URL_THREAT_MESSAGE;
   }

   return userFacingErrorMessage(error, {
      fallback,
      validationMessage: "Check the submitted URL and try again.",
      rateLimitMessage: "Too many verification requests were made in a short period. Wait a moment before trying again.",
      serviceMessage: "TruthLens analysis is temporarily unavailable. Try again shortly.",
      securityMessage: KNOWN_URL_THREAT_MESSAGE,
   });
};

const getSafeSourceUrl = (value) => {
   if (typeof value !== "string") return null;

   try {
      const parsedUrl = new URL(value);
      return parsedUrl.protocol === "http:" || parsedUrl.protocol === "https:" ? value : null;
   } catch {
      return null;
   }
};

const isStandaloneHttpUrl = (value) => {
   if (typeof value !== "string") return false;
   const candidate = value.trim();
   if (!candidate || /\s/.test(candidate)) return false;

   try {
      const parsedUrl = new URL(candidate);
      return (
         (parsedUrl.protocol === "http:" || parsedUrl.protocol === "https:") &&
         Boolean(parsedUrl.hostname)
      );
   } catch {
      return false;
   }
};

const getSourceDetails = (source) => {
   const rawUrl =
      typeof source === "string"
         ? source
         : source && typeof source === "object"
           ? source.url
           : null;
   const url = getSafeSourceUrl(rawUrl);
   if (!url) return { url: null, title: null, hostname: null };

   let hostname = null;
   try {
      hostname = new URL(url).hostname.replace(/^www\./, "");
   } catch {
      hostname = null;
   }

   const title =
      source && typeof source === "object" && typeof source.title === "string" && source.title.trim()
         ? source.title.trim()
         : hostname;

   return { url, title: title || "External source", hostname };
};

const normalizeSourceItems = (sources) => {
   const seen = new Set();
   const normalized = [];

   for (const source of sources || []) {
      const details = getSourceDetails(source);
      if (!details.url || seen.has(details.url)) continue;
      seen.add(details.url);
      normalized.push(details);
   }

   return normalized;
};

const VerifyLoadingState = ({
   mode,
   progress,
   canCancel,
   cancelRequested,
   cancellationError,
   onCancel,
}) => {
   const isMediaCheck = mode === "deepfake";

   if (isMediaCheck) {
      return (
         <div className="verify-loading-container verify-loading-container--media" role="status" aria-live="polite">
            <span className="verify-loading-spinner" aria-hidden="true" />
            <div>
               <p className="verify-loading-text">Analyzing media signals</p>
               <p className="verify-loading-subtext">
                  The model is checking for signals associated with AI-generated imagery.
               </p>
            </div>
         </div>
      );
   }

   const activeStep = Number.isInteger(Number(progress?.step))
      ? Math.min(4, Math.max(1, Number(progress.step)))
      : 1;
   const isCancelling = progress?.phase === "CANCELLING";
   const progressComplete = progress?.complete === true;

   return (
      <div
         className={`verify-loading-container verify-loading-container--claim${isCancelling ? " is-cancelling" : ""}`}
         aria-label="Verification progress"
      >
         <span className="verify-loading-spinner" aria-hidden="true" />
         <p className="verify-loading-text" role="status" aria-live="polite" aria-atomic="true">
            {progress?.label || DEFAULT_VERIFICATION_PROGRESS.label}
         </p>

         <ol className="verify-loading-steps" aria-label="Verification progress">
            {VERIFICATION_PROGRESS_STEPS.map((item) => {
               const isComplete = progressComplete || item.step < activeStep;
               const isActive =
                  item.step === activeStep && !isCancelling && !progressComplete;

               return (
                  <li
                     key={item.step}
                     className={`verify-loading-step${isComplete ? " is-complete" : ""}${isActive ? " is-active" : ""}`}
                     aria-current={isActive ? "step" : undefined}
                  >
                     <span className="verify-loading-step-marker" aria-hidden="true">
                        {isComplete ? "✓" : item.step}
                     </span>
                     <span>{item.label}</span>
                  </li>
               );
            })}
         </ol>

         <button
            type="button"
            className="verify-loading-cancel-btn"
            onClick={onCancel}
            disabled={!canCancel || cancelRequested}
         >
            {cancelRequested ? "Cancelling…" : "Cancel verification"}
         </button>

         {cancellationError && (
            <p className="verify-loading-cancel-error" role="alert">
               {cancellationError}
            </p>
         )}
      </div>
   );
};

const VerdictBadge = ({ verdict }) => {
   const normalizedVerdict = verdict || "UNVERIFIED";
   const config = VERDICT_CONFIG[normalizedVerdict] || VERDICT_CONFIG.UNVERIFIED;
   const presentation = getVerifyResultPresentation(normalizedVerdict);

   return (
      <span className={`result-badge result-badge--${normalizedVerdict.toLowerCase()}`}>
         <Icons name={presentation.badgeIcon} size={15} />
         {config.label}
      </span>
   );
};

const AiConfidence = ({ value, context }) => {
   if (!hasNumericValue(value)) {
      return (
         <section className="result-confidence-na" aria-label="AI confidence unavailable">
            <span aria-hidden="true">
               <Icons name="help-circle" size={17} />
            </span>
            <div>
               <strong>AI confidence unavailable</strong>
               <p>No automated confidence score is available for this result.</p>
            </div>
         </section>
      );
   }

   const numericValue = Number(value);
   const boundedValue = Math.min(100, Math.max(0, numericValue));
   const roundedValue = Math.round(boundedValue);
   const level = getConfidenceLevel(boundedValue);

   return (
      <section className="ai-confidence" aria-label="AI confidence">
         <div className="ai-confidence-heading">
            <span className="ai-confidence-title">
               <Icons name="activity" size={14} aria-hidden="true" />
               AI CONFIDENCE
            </span>
            <span className="ai-confidence-level">{level}</span>
            <strong>{roundedValue}%</strong>
         </div>
         <div
            className="ai-confidence-track"
            role="meter"
            aria-label="AI confidence"
            aria-valuemin="0"
            aria-valuemax="100"
            aria-valuenow={roundedValue}
         >
            <span className="ai-confidence-fill" style={{ width: `${boundedValue}%` }} />
         </div>
         <p>
            {context ||
               (boundedValue < 50
                  ? "Low confidence — human review recommended"
                  : "High confidence based on available data")}
         </p>
      </section>
   );
};

const SourceList = ({
   sources,
   title,
   moreUrl = null,
   moreLabel = "full report",
}) => {
   const sourceItems = normalizeSourceItems(sources);
   if (!sourceItems.length) return null;

   const visibleSources = sourceItems.slice(0, 3);
   const remainingCount = sourceItems.length - visibleSources.length;

   return (
      <section className="result-sources-section result-sources-section--compact" aria-labelledby="verify-sources-title">
         <h3 id="verify-sources-title" className="result-section-title">
            {title}
         </h3>

         <ul className="result-sources-list result-sources-list--compact">
            {visibleSources.map((source) => (
               <li key={source.url}>
                  <a
                     href={source.url}
                     target="_blank"
                     rel="noopener noreferrer"
                     className="result-source-item result-source-item--compact"
                     title={source.url}
                  >
                     <span className="result-source-copy">
                        <strong>{source.title}</strong>
                        {source.hostname && <small> · {source.hostname}</small>}
                     </span>
                     <Icons name="external-link" size={14} aria-hidden="true" />
                  </a>
               </li>
            ))}
         </ul>

         {remainingCount > 0 && (
            <p className="result-source-more">
               +{remainingCount} more {remainingCount === 1 ? "source" : "sources"}
               {moreUrl ? (
                  <>
                     {" "}in <Link to={moreUrl}>{moreLabel}</Link>.
                  </>
               ) : (
                  " available."
               )}
            </p>
         )}
      </section>
   );
};

const OrganizationIdentity = ({ organization }) => {
   const [failedLogoUrl, setFailedLogoUrl] = useState(null);
   const logoUrl = organization?.logo_url || null;
   const canShowLogo = Boolean(logoUrl && failedLogoUrl !== logoUrl);

   if (!organization?.name) return null;

   return (
      <div className="organization-identity">
         {canShowLogo ? (
            <img
               src={logoUrl}
               alt={`${organization.name} logo`}
               className="organization-logo"
               onError={() => setFailedLogoUrl(logoUrl)}
            />
         ) : (
            <span className="organization-monogram" aria-hidden="true">
               {organization.name.charAt(0).toUpperCase()}
            </span>
         )}
         <div>
            <span>Published by</span>
            <strong>{organization.name}</strong>
         </div>
      </div>
   );
};

const ResultCard = ({ result }) => {
   const resolutionSource = result.resolution_source || (result.final_verdict ? "ADJUDICATION" : "AI");
   const isOfficial = resolutionSource === "OFFICIAL_FACT_CHECK";
   const isAdjudication = resolutionSource === "ADJUDICATION";
   const officialFactCheck = isOfficial ? result.official_fact_check : null;
   const organization = officialFactCheck?.organization;
   const officialRoute =
      organization?.public_fact_check_available && organization?.slug && officialFactCheck?.fact_check_id
         ? `/partners/${encodeURIComponent(organization.slug)}/fact-checks/${encodeURIComponent(officialFactCheck.fact_check_id)}`
         : null;

   const displayedVerdict = isAdjudication
      ? result.final_verdict || result.verdict
      : isOfficial
        ? officialFactCheck?.verdict || result.verdict
        : result.ai_verdict || result.verdict;
   const presentation = getVerifyResultPresentation(displayedVerdict);
   const isOutOfScope = displayedVerdict === "OUT_OF_SCOPE";
   const adjudicationReview =
      result.adjudication_review && typeof result.adjudication_review === "object"
         ? result.adjudication_review
         : null;
   const adjudicationOrganization = adjudicationReview?.organization;
   const summary = isOfficial
      ? officialFactCheck?.summary || result.summary
      : isAdjudication
        ? adjudicationReview?.rationale || result.summary
        : result.summary;

   const sources = isOfficial
      ? officialFactCheck?.sources || []
      : result.sources?.length
        ? result.sources
        : result.source_url
          ? [result.source_url]
          : [];
   const hasSources = sources.length > 0;

   const verdictKicker = isAdjudication
      ? "PARTNER VERDICT"
      : isOfficial
        ? "PUBLISHED VERDICT"
        : isOutOfScope
          ? "STATUS"
          : "VERDICT";
   const summaryHeading = isAdjudication
      ? "Decision rationale"
      : isOfficial
        ? "Published summary"
        : isOutOfScope
          ? "What this means"
          : "AI summary";

   const canDiscuss = !isOutOfScope && Boolean(result.id);
   const isEscalation =
      !isOfficial &&
      !isAdjudication &&
      (displayedVerdict === "UNVERIFIED" ||
         (hasNumericValue(result.confidence_score) && Number(result.confidence_score) < 50));

   return (
      <article className={`result-card result-card--modern result-card--${presentation.className}`}>
         <section
            className={`result-verdict-hero result-verdict-hero--${presentation.className}`}
            aria-label={`${verdictKicker}: ${presentation.label}`}
         >
            <span className="result-verdict-icon" aria-hidden="true">
               <Icons
                  name={presentation.icon}
                  size={presentation.iconSize}
                  strokeWidth={presentation.iconStrokeWidth}
               />
            </span>
            <div className="result-verdict-copy">
               <span className="result-verdict-kicker">{verdictKicker}</span>
               <strong className="result-verdict-label">{presentation.label}</strong>
               <p className="result-verdict-description">{presentation.description}</p>
            </div>
         </section>

         {isOfficial && officialFactCheck?.headline && (
            <h2 className="official-headline">{officialFactCheck.headline}</h2>
         )}

         {isOfficial && <OrganizationIdentity organization={organization} />}

         {isAdjudication && (
            <div className="result-review-provenance">
               <Icons name="shield-check" size={16} aria-hidden="true" />
               <div>
                  <strong>
                     {adjudicationOrganization?.name
                        ? `Reviewed by ${adjudicationOrganization.name}`
                        : "Partner reviewed"}
                  </strong>
                  <span>A human partner review determined the verdict shown above.</span>
               </div>
            </div>
         )}

         {result.is_ai_generated && (
            <div className="result-signal-note">
               <Icons name="sparkles" size={15} aria-hidden="true" />
               AI-generated media signals were detected in the submitted content.
            </div>
         )}

         <section className="result-summary-box result-summary-box--modern" aria-labelledby="result-summary-title">
            <h3 id="result-summary-title" className="result-section-title">
               {summaryHeading}
            </h3>
            <p className="result-summary-text">
               {summary ||
                  (isAdjudication
                     ? "This claim was reviewed by a TruthLens partner organization."
                     : "No summary is available for this result.")}
            </p>
         </section>

         {!isOfficial && !isAdjudication && !isOutOfScope && (
            <AiConfidence value={result.confidence_score} context={result.score_context} />
         )}

         {!isOutOfScope && (
            <SourceList
               sources={sources}
               title={isOfficial ? "Published sources" : "Sources"}
               moreUrl={
                  isOfficial && officialRoute
                     ? officialRoute
                     : result.id
                       ? `/analysis/${encodeURIComponent(result.id)}`
                       : null
               }
               moreLabel={isOfficial ? "full fact-check" : "full report"}
            />
         )}

         {isOutOfScope && (
            <section className="result-context-guidance" aria-labelledby="verify-out-of-scope-guidance-title">
               <h3 id="verify-out-of-scope-guidance-title">What to submit instead</h3>
               <p>
                  Submit a specific factual claim about a real person, organization, event, date, place, amount,
                  action, or statement that can be checked against evidence.
               </p>
            </section>
         )}

         {!isOfficial && !isAdjudication && !isOutOfScope && (
            <aside className="result-ai-reminder" aria-label="AI result reminder">
               <span aria-hidden="true">i</span>
               <p>{getAiReminderText(hasSources)}</p>
            </aside>
         )}

         {(result.source_type || (isAdjudication && adjudicationOrganization?.name)) && !isOutOfScope && (
            <div className="result-source-meta" aria-label="Result provenance">
               {isAdjudication && adjudicationOrganization?.name ? (
                  <div>
                     <strong>Reviewed by</strong>
                     <span>{adjudicationOrganization.name}</span>
                  </div>
               ) : (
                  <div>
                     <strong>Source type</strong>
                     <span>{result.source_type}</span>
                  </div>
               )}
            </div>
         )}

         {!isOutOfScope && (
            <div className="result-action-buttons result-action-buttons--modern">
               {isOfficial && officialRoute ? (
                  <>
                     <Link to={officialRoute} className="result-action result-action--primary">
                        Read full fact-check
                        <Icons name="external-link" size={15} aria-hidden="true" />
                     </Link>
                     {result.id && (
                        <Link to={`/analysis/${encodeURIComponent(result.id)}`} className="result-action result-action--secondary">
                           View AI analysis
                           <Icons name="arrow-right" size={15} aria-hidden="true" />
                        </Link>
                     )}
                  </>
               ) : displayedVerdict === "UNVERIFIED" ? (
                  <>
                     {result.thread_id ? (
                        <Link
                           to={`/thread/detail/${encodeURIComponent(result.thread_id)}`}
                           className="result-action result-action--primary"
                        >
                           <Icons name="users" size={15} aria-hidden="true" />
                           View community discussion
                        </Link>
                     ) : canDiscuss ? (
                        <Link
                           to={`/thread/create?claim_id=${encodeURIComponent(result.id)}`}
                           className="result-action result-action--primary"
                        >
                           <Icons name="users" size={15} aria-hidden="true" />
                           Ask the community
                        </Link>
                     ) : null}
                     {result.id && (
                        <Link to={`/analysis/${encodeURIComponent(result.id)}`} className="result-action result-action--secondary">
                           View full report
                           <Icons name="external-link" size={15} aria-hidden="true" />
                        </Link>
                     )}
                  </>
               ) : (
                  <>
                     {result.id && (
                        <Link to={`/analysis/${encodeURIComponent(result.id)}`} className="result-action result-action--primary">
                           <Icons name="search" size={15} aria-hidden="true" />
                           View full report
                        </Link>
                     )}
                     {result.thread_id ? (
                        <Link
                           to={`/thread/detail/${encodeURIComponent(result.thread_id)}`}
                           className="result-action result-action--secondary"
                        >
                           View community discussion
                           <Icons name="external-link" size={15} aria-hidden="true" />
                        </Link>
                     ) : canDiscuss ? (
                        <Link
                           to={`/thread/create?claim_id=${encodeURIComponent(result.id)}`}
                           className="result-action result-action--secondary"
                        >
                           <Icons name={isEscalation ? "flag" : "users"} size={15} aria-hidden="true" />
                           {isEscalation ? "Ask the community" : "Start a community discussion"}
                        </Link>
                     ) : null}
                  </>
               )}
            </div>
         )}
      </article>
   );
};

const TerminalResultCard = ({ result }) => {
   const isCancelled = result?.run_status === "CANCELLED";
   const isOutOfScope = isOutOfScopeAbstention(result);
   const needsContext = isInsufficientContextAbstention(result);
   const title = isCancelled
      ? "Verification cancelled"
      : needsContext
        ? "More context needed"
        : isOutOfScope
          ? "Out of scope"
          : "Analysis finished";
   const detail = isCancelled
      ? result.detail || "No verification result was produced."
      : needsContext
      ? result.detail ||
        "TruthLens cannot reliably identify the exact factual claim yet. Add identifying details such as the full name of the person or organization and, when relevant, the event, amount, project, date, or location involved."
      : isOutOfScope
        ? result.summary ||
          "This input does not contain a sufficiently verifiable public factual claim for automated fact-checking."
        : result.detail || "Analysis finished without a supported automated conclusion.";
   const headerTone = isOutOfScope ? "out-of-scope" : "terminal";
   const icon = isCancelled
      ? "x-circle"
      : isOutOfScope
        ? "alert-octagon"
        : needsContext
          ? "help-circle"
          : "info";

   return (
      <article className="result-card terminal-result-card" aria-labelledby="terminal-result-title">
         <header className={`result-provenance result-provenance--${headerTone}`}>
            <span className="result-provenance-icon" aria-hidden="true">
               <Icons name={icon} size={18} />
            </span>
            <div>
               <h2 id="terminal-result-title">{title}</h2>
               <p>
                  {isCancelled
                     ? "The automated verification was stopped before a result was finalized."
                     : needsContext
                       ? "Verification stopped before evidence retrieval so TruthLens would not guess what you meant."
                       : isOutOfScope
                       ? "No automated factual verdict was produced for this submission."
                       : "No automated verdict is available for this completed analysis."}
               </p>
            </div>
         </header>

         {isOutOfScope && (
            <section className="result-conclusion" aria-labelledby="terminal-conclusion-title">
               <p id="terminal-conclusion-title" className="result-section-title">
                  Analysis outcome
               </p>
               <div className="result-verdict-row">
                  <VerdictBadge verdict="OUT_OF_SCOPE" />
               </div>
            </section>
         )}

         <section className="result-summary-box terminal-result-summary" aria-labelledby="terminal-summary-title">
            <h3 id="terminal-summary-title" className="result-section-title">
               What this means
            </h3>
            <p className="result-summary-text">{detail}</p>
         </section>

         {result.id && (
            <div className="result-action-buttons">
               <Link to={`/analysis/${encodeURIComponent(result.id)}`} className="result-action result-action--secondary">
                  View analysis status
                  <Icons name="arrow-right" size={16} aria-hidden="true" />
               </Link>
            </div>
         )}
      </article>
   );
};

const DeepfakeResult = ({ result }) => {
   const detected = result.detected;

   return (
      <article className="result-card media-result" aria-labelledby="media-result-title">
         <header className="result-provenance result-provenance--ai">
            <span className="result-provenance-icon" aria-hidden="true">
               <Icons name="sparkles" size={18} />
            </span>
            <div>
               <h2 id="media-result-title">Automated image analysis</h2>
               <p>This is a model estimate, not proof that the image is authentic or fabricated.</p>
            </div>
         </header>

         <div className={`media-signal media-signal--${detected ? "detected" : "clear"}`}>
            <Icons name={detected ? "alert-triangle" : "help-circle"} size={18} aria-hidden="true" />
            <strong>{detected ? "AI-generation signals detected" : "No strong AI-generation signals detected"}</strong>
         </div>

         <section className="media-probability" aria-labelledby="media-probability-title">
            <p id="media-probability-title">Model-estimated AI-generation likelihood</p>
            <strong>{result.score === null ? "Unavailable" : `${result.score}%`}</strong>
         </section>

         {result.summary && (
            <section className="result-summary-box" aria-labelledby="media-explanation-title">
               <h3 id="media-explanation-title" className="result-section-title">
                  Model explanation
               </h3>
               <p className="result-summary-text">{result.summary}</p>
            </section>
         )}

         <p className="media-caveat">
            Automated detection can miss sophisticated edits or flag genuine images. Use provenance, original files, and
            corroborating evidence before drawing a conclusion.
         </p>
      </article>
   );
};

function VerifyPage() {
   const { authFetch } = useAuth();
   const [activeTab, setActiveTab] = useState("url");
   const [url, setUrl] = useState("");
   const [text, setText] = useState("");
   const [claimImage, setClaimImage] = useState(null);
   const [claimImagePreview, setClaimImagePreview] = useState(null);
   const [mediaImage, setMediaImage] = useState(null);
   const [mediaImagePreview, setMediaImagePreview] = useState(null);
   const [docFile, setDocFile] = useState(null);
   const [loading, setLoading] = useState(false);
   const [result, setResult] = useState(null);
   const [error, setError] = useState(null);
   const [verificationProgress, setVerificationProgress] = useState(DEFAULT_VERIFICATION_PROGRESS);
   const [activeVerification, setActiveVerification] = useState(null);
   const [cancelRequested, setCancelRequested] = useState(false);
   const [cancellationError, setCancellationError] = useState(null);

   const tabRefs = useRef([]);
   const claimImageInputRef = useRef(null);
   const mediaImageInputRef = useRef(null);
   const docFileInputRef = useRef(null);
   const pollTimerRef = useRef(null);
   const operationRef = useRef(0);
   const resultRef = useRef(null);

   useEffect(() => {
      return () => {
         if (claimImagePreview) URL.revokeObjectURL(claimImagePreview);
      };
   }, [claimImagePreview]);

   useEffect(() => {
      return () => {
         if (mediaImagePreview) URL.revokeObjectURL(mediaImagePreview);
      };
   }, [mediaImagePreview]);

   useEffect(() => {
      return () => {
         operationRef.current += 1;
         if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      };
   }, []);

   useEffect(() => {
      if (result && !loading) resultRef.current?.focus();
   }, [result, loading]);

   const cancelActiveWork = () => {
      operationRef.current += 1;
      if (pollTimerRef.current) {
         clearTimeout(pollTimerRef.current);
         pollTimerRef.current = null;
      }
      setActiveVerification(null);
      setCancelRequested(false);
      setCancellationError(null);
      setVerificationProgress(DEFAULT_VERIFICATION_PROGRESS);
   };

   const beginOperation = () => {
      cancelActiveWork();
      const operationId = operationRef.current;
      setLoading(true);
      setResult(null);
      setError(null);
      setVerificationProgress(DEFAULT_VERIFICATION_PROGRESS);
      setActiveVerification(null);
      setCancelRequested(false);
      setCancellationError(null);
      return operationId;
   };

   const failOperation = (operationId, message) => {
      if (operationRef.current !== operationId) return;
      setError(message);
      setLoading(false);
      setActiveVerification(null);
      setCancelRequested(false);
   };

   const pollForResult = (claimId, operationId) => {
      let pollCount = 0;

      const poll = async () => {
         if (operationRef.current !== operationId) return;
         pollCount += 1;

         if (pollCount > MAX_POLLS) {
            failOperation(operationId, "This analysis is taking longer than expected. You can try again in a moment.");
            return;
         }

         try {
            const data = await authFetch(`${import.meta.env.VITE_API_BASE_URL}/claims/${claimId}/status`);
            if (operationRef.current !== operationId) return;

            if (data.run_status === "FAILED") {
               const failureDetail =
                  typeof data.detail === "string" && data.detail.trim()
                     ? data.detail.trim()
                     : "TruthLens couldn't complete this analysis. Please try again.";
               failOperation(operationId, failureDetail);
               return;
            }

            if (data.run_status === "CANCELLED") {
               setResult(normalizeResult(data, claimId));
               setLoading(false);
               setActiveVerification(null);
               setCancelRequested(false);
               setCancellationError(null);
               return;
            }

            if (data.run_status === "ABSTAINED" || data.run_status === "COMPLETED") {
               setResult(normalizeResult(data, claimId));
               setLoading(false);
               setActiveVerification(null);
               setCancelRequested(false);
               setCancellationError(null);
               return;
            }

            if (data.run_status === "PENDING" || data.run_status === "RUNNING") {
               if (data.progress) setVerificationProgress(data.progress);
               setCancelRequested(data.cancel_requested === true);
               pollTimerRef.current = setTimeout(poll, POLL_INTERVAL_MS);
               return;
            }

            if (data.verdict !== "PENDING") {
               setResult(normalizeResult(data, claimId));
               setLoading(false);
               setActiveVerification(null);
               setCancelRequested(false);
               setCancellationError(null);
               return;
            }

            pollTimerRef.current = setTimeout(poll, POLL_INTERVAL_MS);
         } catch (pollError) {
            failOperation(
               operationId,
               getErrorMessage(pollError, "We could not retrieve the verification result. Please try again."),
            );
         }
      };

      pollTimerRef.current = setTimeout(poll, POLL_INTERVAL_MS);
   };

   const handleSubmissionResponse = (data, operationId) => {
      if (operationRef.current !== operationId) return;

      if (isResolvedMatch(data?.match)) {
         setVerificationProgress({
            phase: "COMPLETE",
            label: "Existing verification found",
            step: 4,
            total_steps: 4,
            complete: true,
         });
         setActiveVerification(null);
         setCancelRequested(false);
         setCancellationError(null);

         pollTimerRef.current = setTimeout(() => {
            if (operationRef.current !== operationId) return;
            setResult(normalizeResult(data.match, data.claim_id));
            setLoading(false);
            pollTimerRef.current = null;
         }, CACHED_RESULT_COMPLETION_DELAY_MS);
         return;
      }

      if (!data?.claim_id) {
         failOperation(operationId, "The verification request did not start correctly. Please try again.");
         return;
      }

      setActiveVerification({
         claimId: String(data.claim_id),
         cancelToken: typeof data.cancel_token === "string" ? data.cancel_token : null,
      });
      setVerificationProgress(DEFAULT_VERIFICATION_PROGRESS);
      pollForResult(data.claim_id, operationId);
   };

   const handleCancelVerification = async () => {
      if (
         !loading ||
         activeTab === "deepfake" ||
         !activeVerification?.claimId ||
         !activeVerification?.cancelToken ||
         cancelRequested
      ) {
         return;
      }

      const operationId = operationRef.current;
      const { claimId, cancelToken } = activeVerification;
      setCancelRequested(true);
      setCancellationError(null);
      setVerificationProgress({
         phase: "CANCELLING",
         label: "Stopping verification",
         step: null,
         total_steps: 4,
      });

      try {
         const data = await authFetch(
            `${import.meta.env.VITE_API_BASE_URL}/claims/${encodeURIComponent(claimId)}/cancel/`,
            {
               method: "POST",
               headers: { "Content-Type": "application/json" },
               body: { cancel_token: cancelToken },
            },
         );
         if (operationRef.current !== operationId) return;

         setCancelRequested(data?.cancel_requested !== false);
         if (data?.progress) setVerificationProgress(data.progress);

         if (data?.run_status === "CANCELLED") {
            setResult(
               normalizeResult(
                  {
                     ...data,
                     verdict: "PENDING",
                     ai_verdict: null,
                     final_verdict: null,
                     detail: data.detail || "This analysis was cancelled.",
                  },
                  claimId,
               ),
            );
            setLoading(false);
            setActiveVerification(null);
            setCancelRequested(false);
         }
      } catch (cancelError) {
         if (operationRef.current !== operationId) return;
         setCancelRequested(false);
         setCancellationError(
            getErrorMessage(
               cancelError,
               "We couldn't cancel this verification yet. The analysis is still running.",
            ),
         );
      }
   };

   const handleUrlVerify = async (event) => {
      event?.preventDefault();
      if (!url.trim()) return;
      const operationId = beginOperation();

      try {
         const data = await authFetch(`${import.meta.env.VITE_API_BASE_URL}/verify-url/`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: { url: url.trim() },
         });
         handleSubmissionResponse(data, operationId);
      } catch (submissionError) {
         failOperation(
            operationId,
            getUrlErrorMessage(submissionError, "We could not submit that URL. Check it and try again."),
         );
      }
   };

   const handleTextVerify = async () => {
      const trimmedText = text.trim();
      if (!trimmedText) return;

      if (isStandaloneHttpUrl(trimmedText)) {
         cancelActiveWork();
         setResult(null);
         setError(STANDALONE_TEXT_URL_MESSAGE);
         setLoading(false);
         return;
      }

      const operationId = beginOperation();

      try {
         const data = await authFetch(`${import.meta.env.VITE_API_BASE_URL}/verify-text/`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: { text: trimmedText },
         });
         handleSubmissionResponse(data, operationId);
      } catch (submissionError) {
         failOperation(
            operationId,
            getErrorMessage(submissionError, "We could not submit that text. Please try again."),
         );
      }
   };

   const handleImageVerify = async () => {
      if (!claimImage) return;
      const operationId = beginOperation();

      try {
         const base64 = await readFileAsDataUrl(claimImage);
         if (operationRef.current !== operationId) return;
         const data = await authFetch(`${import.meta.env.VITE_API_BASE_URL}/analyze/`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: { image_data: base64 },
         });
         handleSubmissionResponse(data, operationId);
      } catch (submissionError) {
         failOperation(
            operationId,
            getErrorMessage(submissionError, "We could not analyze that image. Please try another file."),
         );
      }
   };

   const handleFileVerify = async () => {
      if (!docFile) return;
      const operationId = beginOperation();

      try {
         const base64 = await readFileAsDataUrl(docFile);
         if (operationRef.current !== operationId) return;
         const data = await authFetch(`${import.meta.env.VITE_API_BASE_URL}/verify-file/`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: {
               file_data: base64,
               file_name: docFile.name,
               file_type: docFile.type,
            },
         });
         handleSubmissionResponse(data, operationId);
      } catch (submissionError) {
         failOperation(
            operationId,
            getErrorMessage(submissionError, "We could not analyze that document. Please try again."),
         );
      }
   };

   const handleDeepfakeTest = async () => {
      if (!mediaImage) return;
      const operationId = beginOperation();

      try {
         const base64 = await readFileAsDataUrl(mediaImage);
         if (operationRef.current !== operationId) return;
         const response = await authFetch(`${import.meta.env.VITE_API_BASE_URL}/test-deepfake/`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: { image_data: base64 },
         });
         if (operationRef.current !== operationId) return;
         const probability = Number(response.ai_probability);
         setResult({
            isDeepfakeTest: true,
            score: Number.isFinite(probability) ? (probability * 100).toFixed(1) : null,
            detected: Boolean(response.is_fake),
            summary: response.summary,
         });
         setLoading(false);
         setActiveVerification(null);
         setCancelRequested(false);
         setCancellationError(null);
      } catch (submissionError) {
         failOperation(
            operationId,
            getErrorMessage(submissionError, "The media analysis could not be completed. Please try again."),
         );
      }
   };

   const selectImage = (file, setFile, setPreview, inputRef) => {
      if (!file) return;

      const extension = file.name.split(".").pop()?.toLowerCase();
      if (!IMAGE_TYPES.includes(file.type) && !["jpg", "jpeg", "png", "webp"].includes(extension)) {
         cancelActiveWork();
         setFile(null);
         setPreview(null);
         setResult(null);
         setError("Choose a PNG, JPG, or WEBP image.");
         setLoading(false);
         if (inputRef.current) inputRef.current.value = "";
         return;
      }

      cancelActiveWork();
      setFile(file);
      setPreview(URL.createObjectURL(file));
      setResult(null);
      setError(null);
      setLoading(false);
   };

   const selectDocument = (file) => {
      if (!file) return;
      const extension = file.name.split(".").pop()?.toLowerCase();

      if (!DOCUMENT_EXTENSIONS.includes(extension)) {
         cancelActiveWork();
         setDocFile(null);
         setResult(null);
         setError("Choose a PDF, DOCX, or TXT document.");
         setLoading(false);
         if (docFileInputRef.current) docFileInputRef.current.value = "";
         return;
      }

      cancelActiveWork();
      setDocFile(file);
      setResult(null);
      setError(null);
      setLoading(false);
   };

   const clearFile = (setFile, inputRef, setPreview = null) => {
      cancelActiveWork();
      setFile(null);
      if (setPreview) setPreview(null);
      setResult(null);
      setError(null);
      setLoading(false);
      if (inputRef.current) inputRef.current.value = "";
   };

   const handleTabSwitch = (tab) => {
      if (tab === activeTab) return;
      cancelActiveWork();
      setActiveTab(tab);
      setResult(null);
      setError(null);
      setLoading(false);
   };

   const handleTabKeyDown = (event, index) => {
      let nextIndex = null;
      if (event.key === "ArrowRight" || event.key === "ArrowDown") nextIndex = (index + 1) % VERIFY_MODES.length;
      if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
         nextIndex = (index - 1 + VERIFY_MODES.length) % VERIFY_MODES.length;
      }
      if (event.key === "Home") nextIndex = 0;
      if (event.key === "End") nextIndex = VERIFY_MODES.length - 1;
      if (nextIndex === null) return;

      event.preventDefault();
      handleTabSwitch(VERIFY_MODES[nextIndex].id);
      tabRefs.current[nextIndex]?.focus();
   };

   return (
      <div className="verify-layout">
         <main className={`verify-container ${result && !loading ? "has-result" : ""}`}>
            <header className="verify-header">
               <div className="verify-header-icon" aria-hidden="true">
                  <Icons name="scan-line" size={22} />
               </div>
               <div>
                  <h1 className="verify-title">Verify a claim or check image</h1>
                  <p className="verify-subtitle">
                     Compare claims with available evidence, or check an image for AI-generation signals.
                  </p>
               </div>
            </header>

            <section className="verify-mode-selector" aria-label="Verification method">
               <div className="verify-mode-context">
                  <span>Claim verification</span>
                  <span>AI image detection</span>
               </div>
               <div className="verify-tabs" role="tablist" aria-label="Choose what to analyze">
                  {VERIFY_MODES.map((mode, index) => (
                     <button
                        key={mode.id}
                        ref={(element) => {
                           tabRefs.current[index] = element;
                        }}
                        id={`verify-tab-${mode.id}`}
                        type="button"
                        role="tab"
                        aria-selected={activeTab === mode.id}
                        aria-controls="verify-mode-panel"
                        tabIndex={activeTab === mode.id ? 0 : -1}
                        className={`verify-tab-btn ${mode.group === "media" ? "verify-tab-btn--media" : ""} ${activeTab === mode.id ? "active" : ""}`}
                        onClick={() => handleTabSwitch(mode.id)}
                        onKeyDown={(event) => handleTabKeyDown(event, index)}
                     >
                        <Icons name={mode.icon} size={16} aria-hidden="true" />
                        {mode.label}
                     </button>
                  ))}
               </div>
            </section>

            <div className="verify-body">
               <div className="verify-body-left">
                  {loading && (
                     <VerifyLoadingState
                        mode={activeTab}
                        progress={verificationProgress}
                        canCancel={Boolean(activeVerification?.cancelToken)}
                        cancelRequested={cancelRequested}
                        cancellationError={cancellationError}
                        onCancel={handleCancelVerification}
                     />
                  )}

                  {error && (
                     <div className="verify-error" role="alert">
                        <Icons name="alert-triangle" size={17} aria-hidden="true" />
                        <span>{error}</span>
                     </div>
                  )}

                  <section
                     id="verify-mode-panel"
                     role="tabpanel"
                     aria-labelledby={`verify-tab-${activeTab}`}
                     className="verify-panel box-panel"
                  >
                     {activeTab === "url" && (
                        <form onSubmit={handleUrlVerify}>
                           <PanelHeading
                              icon="link"
                              title="Check a URL-based claim"
                              description="Submit a public article or post. TruthLens will analyze its claim and available source context."
                           />
                           <label className="field-label" htmlFor="verify-url-input">
                              Article or post URL
                           </label>
                           <div className="url-input-row">
                              <input
                                 id="verify-url-input"
                                 type="url"
                                 inputMode="url"
                                 className="verify-input"
                                 placeholder="https://example.com/article"
                                 value={url}
                                 onChange={(event) => {
                                    setUrl(event.target.value);
                                    setResult(null);
                                    setError(null);
                                 }}
                                 disabled={loading}
                                 required
                                 aria-describedby="verify-url-hint"
                              />
                              <SubmitButton loading={loading} disabled={!url.trim()} label="Verify URL" />
                           </div>
                           <p id="verify-url-hint" className="panel-hint">
                              Public pages work best. Paywalls and sign-in walls may limit the available evidence.
                           </p>
                        </form>
                     )}

                     {activeTab === "text" && (
                        <>
                           <PanelHeading
                              icon="file-text"
                              title="Check a written claim"
                              description="Paste one clear factual claim, quotation, or short post for focused analysis."
                           />
                           <label className="field-label" htmlFor="verify-text-input">
                              Claim text
                           </label>
                           <textarea
                              id="verify-text-input"
                              className="verify-input verify-textarea"
                              placeholder="Paste the claim you want to check…"
                              value={text}
                              onChange={(event) => {
                                 setText(event.target.value);
                                 setResult(null);
                                 setError(null);
                              }}
                              disabled={loading}
                              rows={6}
                              aria-describedby="verify-text-hint"
                           />
                           <button
                              type="button"
                              className="verify-submit-btn full-width"
                              onClick={handleTextVerify}
                              disabled={loading || !text.trim()}
                           >
                              <Icons name="search" size={16} aria-hidden="true" />
                              Verify text
                           </button>
                           <p id="verify-text-hint" className="panel-hint">
                              Keep the wording specific. Context such as dates, places, and named people can improve the
                              analysis.
                           </p>
                        </>
                     )}

                     {activeTab === "image" && (
                        <>
                           <PanelHeading
                              icon="image"
                              title="Verify a claim shown in an image"
                              description="Upload a screenshot or image containing text. TruthLens will extract and analyze the claim."
                           />
                           <UploadZone
                              previewUrl={claimImagePreview}
                              file={claimImage}
                              inputRef={claimImageInputRef}
                              accept="image/jpeg,image/png,image/webp"
                              hint="PNG, JPG, or WEBP"
                              onSelect={(file) =>
                                 selectImage(file, setClaimImage, setClaimImagePreview, claimImageInputRef)
                              }
                              onRemove={() => clearFile(setClaimImage, claimImageInputRef, setClaimImagePreview)}
                              previewAlt="Selected claim image preview"
                           />
                           <button
                              type="button"
                              className="verify-submit-btn full-width"
                              onClick={handleImageVerify}
                              disabled={loading || !claimImage}
                           >
                              <Icons name="scan-line" size={16} aria-hidden="true" />
                              Verify image claim
                           </button>
                        </>
                     )}

                     {activeTab === "file" && (
                        <>
                           <PanelHeading
                              icon="file"
                              title="Verify claims in a document"
                              description="Upload a supported document so TruthLens can extract and analyze its claims."
                           />
                           <UploadZone
                              file={docFile}
                              inputRef={docFileInputRef}
                              accept=".pdf,.docx,.txt"
                              hint="PDF, DOCX, or TXT"
                              onSelect={selectDocument}
                              onRemove={() => clearFile(setDocFile, docFileInputRef)}
                           />
                           <button
                              type="button"
                              className="verify-submit-btn full-width"
                              onClick={handleFileVerify}
                              disabled={loading || !docFile}
                           >
                              <Icons name="scan-line" size={16} aria-hidden="true" />
                              Verify document
                           </button>
                        </>
                     )}

                     {activeTab === "deepfake" && (
                        <>
                           <PanelHeading
                              icon="sparkles"
                              title="Check for AI-generated image signals"
                              description="Estimate whether an image contains patterns associated with AI generation. This does not verify the image's claim."
                              tone="media"
                           />
                           <UploadZone
                              previewUrl={mediaImagePreview}
                              file={mediaImage}
                              inputRef={mediaImageInputRef}
                              accept="image/jpeg,image/png,image/webp"
                              hint="PNG, JPG, or WEBP"
                              onSelect={(file) =>
                                 selectImage(file, setMediaImage, setMediaImagePreview, mediaImageInputRef)
                              }
                              onRemove={() => clearFile(setMediaImage, mediaImageInputRef, setMediaImagePreview)}
                              previewAlt="Selected media preview"
                           />
                           <button
                              type="button"
                              className="verify-submit-btn full-width"
                              onClick={handleDeepfakeTest}
                              disabled={loading || !mediaImage}
                           >
                              <Icons name="scan-line" size={16} aria-hidden="true" />
                              Check for AI-generated image signals
                           </button>
                           <p className="panel-hint">
                              Automated image detection is one signal, not proof of authenticity or manipulation.
                           </p>
                        </>
                     )}
                  </section>
               </div>

               {result && !loading && (
                  <div ref={resultRef} className="verify-body-right verify-result-animator" tabIndex="-1">
                     {result.isDeepfakeTest ? (
                        <DeepfakeResult result={result} />
                     ) : isLifecycleOnlyResult(result) ? (
                        <TerminalResultCard result={result} />
                     ) : (
                        <ResultCard result={result} />
                     )}
                  </div>
               )}
            </div>
         </main>
      </div>
   );
}

const readFileAsDataUrl = (file) =>
   new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error("The selected file could not be read."));
      reader.readAsDataURL(file);
   });

const PanelHeading = ({ icon, title, description, tone = "claim" }) => (
   <header className={`panel-heading panel-heading--${tone}`}>
      <span className="panel-heading-icon" aria-hidden="true">
         <Icons name={icon} size={18} />
      </span>
      <div>
         <h2>{title}</h2>
         <p>{description}</p>
      </div>
   </header>
);

const SubmitButton = ({ loading, disabled, label }) => (
   <button type="submit" className="verify-submit-btn" disabled={loading || disabled}>
      <Icons name="search" size={16} aria-hidden="true" />
      {label}
   </button>
);

const UploadZone = ({ previewUrl, file, inputRef, accept, hint, onSelect, onRemove, previewAlt }) => {
   const handleDrop = (event) => {
      event.preventDefault();
      onSelect(event.dataTransfer.files?.[0]);
   };

   return (
      <div
         className={`upload-zone ${file ? "has-file" : ""}`}
         onDrop={handleDrop}
         onDragOver={(event) => event.preventDefault()}
      >
         {file ? (
            <div className="upload-preview">
               {previewUrl ? (
                  <img src={previewUrl} alt={previewAlt} className="image-preview" />
               ) : (
                  <div className="file-preview-box">
                     <Icons name="file-text" size={32} aria-hidden="true" />
                     <p className="file-name">{file.name}</p>
                     <p className="file-size">{(file.size / 1024 / 1024).toFixed(2)} MB</p>
                  </div>
               )}
               <button type="button" className="remove-file-btn" onClick={onRemove}>
                  <Icons name="x" size={15} aria-hidden="true" />
                  Remove file
               </button>
            </div>
         ) : (
            <button type="button" className="upload-zone-trigger" onClick={() => inputRef.current?.click()}>
               <span className="upload-zone-icon" aria-hidden="true">
                  <Icons name="upload" size={24} />
               </span>
               <span className="upload-zone-title">Drop a file here or choose from your device</span>
               <span className="upload-zone-hint">{hint}</span>
            </button>
         )}
         <input
            ref={inputRef}
            type="file"
            accept={accept}
            className="hidden-file-input"
            tabIndex={-1}
            onChange={(event) => onSelect(event.target.files?.[0])}
         />
      </div>
   );
};

export default VerifyPage;
