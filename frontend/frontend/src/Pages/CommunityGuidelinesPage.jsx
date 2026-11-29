import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";

import { resolveApiEndpoint } from "../utils/api";
import { activePolicySection, normalizePolicyHash, policyLoadErrorKind, ruleAnchorId } from "../utils/communityGovernanceNavigation";
import "./CommunityGuidelinesPage.css";

function CommunityGuidelinesContent({ requestedVersion, locationHash }) {
   const [policy, setPolicy] = useState(null);
   const [error, setError] = useState(null);
   const [attempt, setAttempt] = useState(0);
   const [activeSection, setActiveSection] = useState("");

   useEffect(() => {
      let active = true;
      const controller = new AbortController();
      const endpoint = resolveApiEndpoint("COMMUNITY_GUIDELINES");
      const url = requestedVersion
         ? `${endpoint}?${new URLSearchParams({ version: requestedVersion }).toString()}`
         : endpoint;

      fetch(url, { signal: controller.signal })
         .then(async (response) => {
            if (!response.ok) {
               const error = new Error("Policy request failed");
               error.status = response.status;
               throw error;
            }
            return response.json();
         })
         .then((payload) => {
            if (!active) return;
            setPolicy(payload);
            setError(null);
         })
         .catch((requestError) => {
            if (active) setError(policyLoadErrorKind(requestError.status, requestedVersion));
         });

      return () => {
         active = false;
         controller.abort();
      };
   }, [requestedVersion, attempt]);

   useEffect(() => {
      if (!policy && !error) return undefined;

      const frame = window.requestAnimationFrame(() => {
         if (error || !locationHash) {
            window.scrollTo({ top: 0, left: 0, behavior: "auto" });
            return;
         }

         const targetId = normalizePolicyHash(locationHash);
         const target = targetId ? document.getElementById(targetId) : null;
         if (!target || !target.closest(".community-guidelines-content")) return;

         target.scrollIntoView({ block: "start", behavior: "auto" });
         target.focus({ preventScroll: true });
      });

      return () => window.cancelAnimationFrame(frame);
   }, [locationHash, policy, error]);

   useEffect(() => {
      if (!policy) return undefined;
      let frame = 0;
      const update = () => {
         frame = 0;
         const sections = Array.from(document.querySelectorAll(".community-guidelines-content > section[id]"));
         setActiveSection(activePolicySection(sections.map((section) => ({
            id: section.id, top: section.getBoundingClientRect().top,
         }))));
      };
      const schedule = () => { if (!frame) frame = window.requestAnimationFrame(update); };
      schedule();
      window.addEventListener("scroll", schedule, { passive: true });
      window.addEventListener("resize", schedule);
      return () => {
         window.removeEventListener("scroll", schedule);
         window.removeEventListener("resize", schedule);
         window.cancelAnimationFrame(frame);
      };
   }, [policy, locationHash]);

   if (error) {
      return (
         <div className="community-guidelines-page">
            <section className="community-guidelines-state" role="alert">
               <h1>{error === "version_unavailable" ? "Community Guidelines version unavailable" : "Community Guidelines unavailable"}</h1>
               <p>
                  {error === "version_unavailable"
                     ? `TruthLens does not have Community Guidelines version ${requestedVersion}.`
                     : "We couldn’t load the Community Guidelines. Please try again."}
               </p>
               {error === "version_unavailable" ? (
                  <Link to="/community-guidelines">View current Guidelines</Link>
               ) : (
                  <button className="community-guidelines-retry" type="button" onClick={() => {
                     setError(null);
                     setAttempt((value) => value + 1);
                  }}>Try again</button>
               )}
            </section>
         </div>
      );
   }

   if (!policy) {
      return (
         <div className="community-guidelines-page">
            <section className="community-guidelines-state" role="status">
               <p>Loading Community Guidelines…</p>
            </section>
         </div>
      );
   }

   const enforcement = policy.account_enforcement;
   const explanation = policy.public_explanation;
   const restrictionCapabilities = explanation?.restriction_capabilities;
   const versionQuery = requestedVersion ? `?version=${encodeURIComponent(requestedVersion)}` : "";

   return (
      <div className="community-guidelines-page">
         <header className="community-guidelines-hero">
            <span>TruthLens Community</span>
            <h1>{policy.title}</h1>
            <p>
               {explanation ? "Learn what is allowed in the TruthLens Community and how Platform Safety, the team that reviews reports, makes decisions." : "These rules explain safe Community participation and how Platform Safety reviews Community conduct."}
            </p>
            <small>
               Version {policy.version}
               {policy.published_on ? ` · Published ${policy.published_on}` : " · Release date pending"}
            </small>
         </header>

         <div className="community-guidelines-layout">
            <aside className="community-guidelines-toc" aria-label="On this page">
               <strong>On this page</strong>
               <nav>
                  {[
                     ["how-reporting-works", "How reporting works"],
                     ["verification-boundary", explanation ? "When to report or use Verify" : "Safety and fact-checking"],
                     ...(explanation ? [["how-safety-works", "How Safety decisions work"]] : []),
                     ["community-rules", "Community safety rules"],
                     ...policy.rules.map((rule) => [ruleAnchorId(rule.code), rule.title]),
                     ...(enforcement ? [["account-enforcement", explanation ? "Warnings and restrictions" : "Account actions"]] : []),
                     ...(restrictionCapabilities ? [["restriction-access", "During a restriction"]] : []),
                     ...(enforcement ? [["reviews", explanation ? "Requesting a review" : "Review and continued access"]] : []),
                     ...(explanation ? [["scope-limitations", "Other important information"]] : []),
                     ["version-history", "Version history"],
                  ].map(([id, label]) => (
                     <Link key={id} to={`${versionQuery}#${id}`} aria-current={activeSection === id ? "location" : undefined}>
                        {label}
                     </Link>
                  ))}
               </nav>
            </aside>

            <article className="community-guidelines-content">
               <section id="how-reporting-works" tabIndex="-1">
                  <h2>How reporting works</h2>
                  <p>{policy.reporting_note}</p>
                  {explanation?.partner_publishing && <p>{explanation.partner_publishing}</p>}
                  <p>
                     Reporting sends content to Platform Safety for review. A report does not automatically remove content
                     and does not automatically prove that the selected concern occurred.
                  </p>
               </section>

               <section id="verification-boundary" className="community-guidelines-callout" tabIndex="-1">
                  <h2>{explanation ? "When to report or use Verify" : "Safety and fact-checking are different"}</h2>
                  <p>{policy.verification_boundary}</p>
                  {explanation && <div className="community-guidelines-choice-grid">
                     <div>
                        <strong>Report</strong>
                        <span>Use this when Community content may break a safety rule.</span>
                     </div>
                     <div>
                        <strong>Verify</strong>
                        <span>Use this when you think a factual claim may be wrong or misleading.</span>
                     </div>
                  </div>}
               </section>

               {explanation ? (
                  <section id="how-safety-works" tabIndex="-1">
                     <h2>How Safety decisions work</h2>
                     <p>Reports and Staff flags bring content to Platform Safety for review. They do not decide the result.</p>
                     <ol className="community-guidelines-process">
                        {explanation.process_steps.map((step) => (
                           <li key={step.title}>
                              <strong>{step.title}</strong>
                              <span>{step.description}</span>
                           </li>
                        ))}
                     </ol>
                  </section>
               ) : null}

               <section id="community-rules" tabIndex="-1">
                  <h2>Community safety rules</h2>
                  <p>
                     Platform Safety reviews the content and context before deciding whether
                     one of the rules below was violated.
                  </p>
               </section>

               {policy.rules.map((rule) => (
                  <section key={rule.code} id={ruleAnchorId(rule.code)} tabIndex="-1">
                     <h2>{rule.title}</h2>
                     <p>{rule.description}</p>
                     {rule.examples?.length ? (
                        <div className="community-guidelines-rule-extra">
                           <h3>Common examples</h3>
                           <ul>
                              {rule.examples.map((example) => (
                                 <li key={example}>{example}</li>
                              ))}
                           </ul>
                        </div>
                     ) : null}
                     {rule.boundary ? (
                        <div className="community-guidelines-boundary">
                           <strong>What is not automatically a violation</strong>
                           <p>{rule.boundary}</p>
                        </div>
                     ) : null}
                  </section>
               ))}

               {enforcement ? (
                  <section id="account-enforcement" className="community-guidelines-enforcement" tabIndex="-1">
                     <h2>{explanation ? "Warnings and restrictions" : "Community account enforcement"}</h2>
                     <p>{enforcement.overview}</p>

                     <div className="community-guidelines-action-list">
                        {enforcement.actions.map((action) => (
                           <div key={action.code} className="community-guidelines-action">
                              <h3>{action.title}</h3>
                              <p>{action.description}</p>
                           </div>
                        ))}
                     </div>

                     <h3>How Platform Safety decides</h3>
                     <p>{enforcement.decision_factors}</p>
                     <p>{enforcement.automation_boundary}</p>
                  </section>
               ) : null}

               {restrictionCapabilities ? (
                  <section id="restriction-access" tabIndex="-1">
                     <h2>During a Community restriction</h2>
                     <p>
                        A Community restriction limits participation. It does not disable the whole TruthLens account.
                     </p>
                     <div className="community-guidelines-permission-grid">
                        <div>
                           <h3>Still available</h3>
                           <ul>
                              {restrictionCapabilities.available.map((item) => (
                                 <li key={item.code}>{item.label}</li>
                              ))}
                           </ul>
                        </div>
                        <div>
                           <h3>Not available while restricted</h3>
                           <ul>
                              {restrictionCapabilities.unavailable.map((item) => (
                                 <li key={item.code}>{item.label}</li>
                              ))}
                           </ul>
                        </div>
                     </div>
                  </section>
               ) : null}

               {explanation ? (
                  <section id="reviews" tabIndex="-1">
                     <h2>Requesting a review</h2>
                     <div className="community-guidelines-review-grid">
                        <div>
                           <h3>Review a content removal</h3>
                           <p>{explanation.content_reconsideration}</p>
                        </div>
                        <div>
                           <h3>Review a warning or restriction</h3>
                           <p>{explanation.account_action_review}</p>
                           <p>{enforcement.review_right}</p>
                        </div>
                     </div>
                     <p>
                        If Platform Safety overturns a content removal, any warning or restriction based on that removal
                        no longer applies.
                     </p>
                  </section>
               ) : enforcement ? (
                  <section id="reviews" tabIndex="-1">
                     <h2>Review and continued access</h2>
                     <p>{enforcement.review_right}</p>
                     <p>{enforcement.reporting_while_restricted}</p>
                     <p>{enforcement.ban_evasion}</p>
                     <p>{enforcement.profile_reporting_limitation}</p>
                  </section>
               ) : null}

               {explanation && enforcement ? (
                  <section id="scope-limitations" tabIndex="-1">
                     <h2>Other important information</h2>
                     <p>{enforcement.reporting_while_restricted}</p>
                     <p>{enforcement.ban_evasion}</p>
                     <p>{enforcement.profile_reporting_limitation}</p>
                     <div className="community-guidelines-safety-note" role="note">
                        <strong>Immediate safety concern?</strong>
                        <p>{explanation.immediate_safety_note}</p>
                     </div>
                  </section>
               ) : null}

               <section id="version-history" tabIndex="-1">
                  <h2>Version history</h2>
                  <p className="community-guidelines-version-note">
                     Older versions remain available so past Safety decisions can be read
                     against the policy version that applied when they were made.
                  </p>
                  <div className="community-guidelines-version-list">
                     {policy.versions.map((version) => (
                        <Link
                           key={version.version}
                           className={`community-guidelines-version ${version.version === policy.version ? "is-viewing" : ""}`}
                           to={
                              version.current
                                 ? "/community-guidelines"
                                 : `/community-guidelines?version=${encodeURIComponent(version.version)}`
                           }
                        >
                           <span>
                              <strong>Version {version.version}</strong>
                              <small>{version.published_on || "Release date pending"}</small>
                           </span>
                           <p>{version.summary}</p>
                           {version.version === policy.version && <em>Viewing</em>}
                        </Link>
                     ))}
                  </div>
               </section>
            </article>
         </div>
      </div>
   );
}

function CommunityGuidelinesPage() {
   const location = useLocation();
   const searchParams = new URLSearchParams(location.search);
   const requestedVersion = (searchParams.get("version") || "")
      .split("#", 1)[0]
      .trim();

   return (
      <CommunityGuidelinesContent
         key={requestedVersion || "current"}
         requestedVersion={requestedVersion}
         locationHash={location.hash}
      />
   );
}

export default CommunityGuidelinesPage;
