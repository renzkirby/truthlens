import React from "react";
import { renderToString } from "react-dom/server";
import {
   Sparkles,
   ShieldCheck,
   Check,
   CheckCircle,
   X,
   XCircle,
   AlertTriangle,
   HelpCircle,
   Activity,
   Search,
   Users,
   ExternalLink,
} from "lucide-react";
import { state } from "./state.js";
import { loadTruthLensFont } from "./fonts.js";
import {
   getAiResultReminderText,
   getConfidenceLevel,
   getVerdictPresentation,
   shouldShowAiResultReminder,
   shouldShowResultActions,
} from "./verdictPresentation.js";

void loadTruthLensFont();

const COMMUNITY_PLATFORM_URL = state.WEB_APP_BASE_URL;
const TRUTHLENS_LOGO_URL = chrome.runtime.getURL("truthlens_logo.png");

// Pre-render icons
const iconSparkles = renderToString(React.createElement(Sparkles, { size: 14 }));
const iconShield = renderToString(React.createElement(ShieldCheck, { size: 16 }));
const iconCheck = renderToString(React.createElement(CheckCircle, { size: 16 }));
const iconX = renderToString(React.createElement(XCircle, { size: 16 }));
const iconHeroCheck = renderToString(React.createElement(Check, { size: 24, strokeWidth: 2.5 }));
const iconHeroX = renderToString(React.createElement(X, { size: 24, strokeWidth: 2.5 }));
const iconAlert = renderToString(React.createElement(AlertTriangle, { size: 16 }));
const iconHelp = renderToString(React.createElement(HelpCircle, { size: 16 }));
const iconActivity = renderToString(React.createElement(Activity, { size: 12 }));
const iconSearch = renderToString(React.createElement(Search, { size: 16 }));
const iconUsers = renderToString(React.createElement(Users, { size: 16 }));
const iconExternal = renderToString(React.createElement(ExternalLink, { size: 12 }));

// Compose pure verdict presentation tokens with the matching Lucide icon.
function getVerdictUI(verdict) {
   const presentation = getVerdictPresentation(verdict);
   const icons = {
      fact: iconCheck,
      fake: iconX,
      misleading: iconAlert,
      satire: iconSparkles,
      "out-of-scope": iconHelp,
      unverified: iconHelp,
   };
   const heroIcons = {
      fact: iconHeroCheck,
      fake: iconHeroX,
      misleading: iconAlert,
      satire: iconSparkles,
      "out-of-scope": iconHelp,
      unverified: iconHelp,
   };
   const legacyColors = {
      fact: "#10b981",
      fake: "#ef4444",
      misleading: "#f59e0b",
      satire: "#8b5cf6",
      "out-of-scope": "#9ca3af",
      unverified: "#ebdc09",
   };

   return {
      ...presentation,
      // Keep the historical title color for institutional/publication cards.
      color: legacyColors[presentation.className] || "#9ca3af",
      class: presentation.className,
      text: presentation.label,
      icon: icons[presentation.className] || iconHelp,
      heroIcon: heroIcons[presentation.className] || iconHelp,
   };
}

function escapeHtml(value) {
   const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
   return String(value ?? "").replace(/[&<>"']/g, (character) => entities[character]);
}

function truthLensBrandHTML() {
   return `
      <div class="truthlens-brand-title" aria-label="TruthLens">
         <img class="truthlens-brand-logo" src="${escapeHtml(TRUTHLENS_LOGO_URL)}" alt="" aria-hidden="true">
         <span>TruthLens</span>
      </div>
   `;
}

function nonblankText(value) {
   return typeof value === "string" && value.trim() ? value : "";
}

function isRecord(value) {
   return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isPublishedInstitutionalResult(result) {
   const publication = result.official_fact_check;
   return (
      result.resolution_source === "OFFICIAL_FACT_CHECK" &&
      isRecord(publication) &&
      [publication.fact_check_id, publication.verdict, publication.headline, publication.summary].some(nonblankText)
   );
}

// Attribute escaping and URL validation serve different purposes.
function safeHttpUrl(value) {
   if (
      typeof value !== "string" ||
      Array.from(value).some((character) => character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127)
   )
      return null;
   if (!/^https?:\/\//i.test(value.trim())) return null;
   try {
      const url = new URL(value.trim());
      return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password ? url.href : null;
   } catch {
      return null;
   }
}

function normalizeEvidenceSources(sources, sourceUrl) {
   const candidates = Array.isArray(sources) && sources.length > 0 ? sources : sourceUrl ? [sourceUrl] : [];
   const seen = new Set();
   const normalized = [];

   for (const source of candidates) {
      const rawUrl = typeof source === "string" ? source : isRecord(source) ? source.url : null;
      const url = safeHttpUrl(rawUrl);
      if (!url || seen.has(url)) continue;

      seen.add(url);

      let title = isRecord(source) ? nonblankText(source.title).trim() : "";
      if (!title) {
         try {
            title = new URL(url).hostname.replace(/^www\./i, "");
         } catch {
            title = "External source";
         }
      }

      let hostname = "";
      try {
         hostname = new URL(url).hostname.replace(/^www\./i, "");
      } catch {
         hostname = "";
      }

      normalized.push({ url, title, hostname });
   }

   return normalized;
}

function compactSourcesHTML({
   sources,
   sourceUrl,
   moreUrl = null,
   moreLabel = "full report",
   showHeading = true,
   showDomain = false,
}) {
   const normalizedSources = normalizeEvidenceSources(sources, sourceUrl);
   if (!normalizedSources.length) return "";

   const visibleSources = normalizedSources.slice(0, 3);
   const remainingCount = normalizedSources.length - visibleSources.length;
   const safeMoreUrl = safeHttpUrl(moreUrl);

   const sourceLinks = visibleSources
      .map(
         (source) => `
            <a
               class="truthlens-source-link"
               href="${escapeHtml(source.url)}"
               target="_blank"
               rel="noopener noreferrer"
               title="${escapeHtml(source.url)}"
            >
               <span class="truthlens-source-copy">
                  <strong>${escapeHtml(source.title)}</strong>
                  ${showDomain && source.hostname ? `<span class="truthlens-source-domain"> · ${escapeHtml(source.hostname)}</span>` : ""}
               </span>
               <span class="truthlens-source-arrow" aria-hidden="true">↗</span>
            </a>
         `,
      )
      .join("");

   let moreHTML = "";
   if (remainingCount > 0) {
      const countLabel = `+${remainingCount} more ${remainingCount === 1 ? "source" : "sources"}`;
      moreHTML = safeMoreUrl
         ? `<p class="truthlens-source-more">${countLabel} in <a href="${escapeHtml(safeMoreUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(moreLabel)}</a>.</p>`
         : `<p class="truthlens-source-more">${countLabel} available.</p>`;
   }

   return `
      <section class="truthlens-compact-sources" aria-label="Sources">
         ${showHeading ? '<strong class="truthlens-source-heading">Sources</strong>' : ""}
         <div class="truthlens-source-list">
            ${sourceLinks}
         </div>
         ${moreHTML}
      </section>
   `;
}

function communityBaseUrl() {
   const safeUrl = safeHttpUrl(COMMUNITY_PLATFORM_URL);
   if (!safeUrl) return null;
   const url = new URL(safeUrl);
   return url.search || url.hash ? null : safeUrl.replace(/\/+$/, "");
}

function pathComponent(value) {
   const text = typeof value === "number" && Number.isFinite(value) ? String(value) : nonblankText(value).trim();
   if (!text || text === "." || text === "..") return null;
   try {
      return encodeURIComponent(text);
   } catch {
      return null;
   }
}

function publicReachAttributes(organizationSlug, publicationId, surface) {
   if (
      typeof organizationSlug !== "string" ||
      !/^[a-zA-Z0-9_-]{1,255}$/.test(organizationSlug) ||
      typeof publicationId !== "string" ||
      !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(publicationId)
   )
      return "";
   return `data-reach-organization-slug="${escapeHtml(organizationSlug)}" data-reach-publication-id="${escapeHtml(publicationId)}" data-reach-surface="${escapeHtml(surface)}"`;
}

function instrumentPublicPublicationLinks(card) {
   if (!card.isConnected) return;
   for (const link of card.querySelectorAll("a[data-reach-surface]")) {
      const send = (eventType) => {
         try {
            const pending = chrome.runtime.sendMessage({
               type: "RECORD_PUBLIC_REACH",
               event_type: eventType,
               source_surface: link.dataset.reachSurface,
               organization_slug: link.dataset.reachOrganizationSlug,
               publication_id: link.dataset.reachPublicationId,
            });
            pending?.catch(() => {});
         } catch {
            // A disconnected extension must never interfere with the card/link.
         }
      };
      send("EXTENSION_PUBLICATION_IMPRESSION");
      link.addEventListener("click", (event) => {
         if (event.isTrusted) send("EXTENSION_PUBLICATION_CLICK");
      });
      link.addEventListener("auxclick", (event) => {
         if (event.isTrusted && event.button === 1) send("EXTENSION_PUBLICATION_CLICK");
      });
   }
}

function initializeOrganizationLogos(card) {
   if (!card) return;

   for (const logo of card.querySelectorAll("img[data-truthlens-organization-logo]")) {
      const fallback = logo.previousElementSibling;
      const showLogo = () => {
         if (!logo.naturalWidth) return;
         logo.hidden = false;
         if (fallback) fallback.hidden = true;
      };
      const retainFallback = () => {
         if (fallback) fallback.hidden = false;
         logo.remove();
      };

      logo.addEventListener("load", showLogo, { once: true });
      logo.addEventListener("error", retainFallback, { once: true });
      if (logo.complete) {
         if (logo.naturalWidth) showLogo();
         else retainFallback();
      }
   }
}

function relatedPublicationsHTML(claim) {
   if (claim.resolution_source === "OFFICIAL_FACT_CHECK" || !Array.isArray(claim.related_fact_checks)) return "";
   const baseUrl = communityBaseUrl();
   if (!baseUrl) return "";
   const entries = [];
   for (const publication of claim.related_fact_checks) {
      if (!isRecord(publication) || !isRecord(publication.organization)) continue;
      const organization = publication.organization;
      const rawSlug = nonblankText(organization.slug).trim();
      const rawId = nonblankText(publication.fact_check_id).trim();
      const headline = nonblankText(publication.headline);
      const organizationName = nonblankText(organization.name);
      if (
         organization.public_fact_check_available !== true ||
         !headline ||
         !organizationName ||
         !/^[a-zA-Z0-9_-]+$/.test(rawSlug) ||
         !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(rawId)
      )
         continue;
      const slug = pathComponent(rawSlug);
      const publicationId = pathComponent(rawId);
      if (!slug || !publicationId) continue;
      const articleUrl = `${baseUrl}/partners/${slug}/fact-checks/${publicationId}`;
      const logoUrl = safeHttpUrl(organization.logo_url);
      const initial = escapeHtml(Array.from(organizationName.trim())[0]?.toUpperCase() || "?");
      entries.push(`
         <div class="truthlens-related-publication">
            <p class="truthlens-related-publication-headline">${escapeHtml(headline)}</p>
            <div class="truthlens-related-publication-byline">
               <span class="truthlens-related-publication-mark" aria-hidden="true"><span>${initial}</span>${logoUrl ? `<img class="truthlens-organization-logo" data-truthlens-organization-logo hidden src="${escapeHtml(logoUrl)}" alt="" referrerpolicy="no-referrer">` : ""}</span>
               <span class="truthlens-related-publication-org">Published by ${escapeHtml(organizationName)}</span>
            </div>
            <a class="truthlens-related-publication-link" ${publicReachAttributes(rawSlug, rawId, "EXTENSION_RELATED_FACT_CHECK")} href="${escapeHtml(articleUrl)}" target="_blank" rel="noopener noreferrer">Read related fact-check ${iconExternal}</a>
         </div>
      `);
      if (entries.length === 3) break;
   }
   if (!entries.length) return "";
   return `
      <section class="truthlens-related-publications" aria-labelledby="truthlens-related-publications-title">
         <h2 id="truthlens-related-publications-title" class="truthlens-related-publications-title">Related TruthLens fact-check</h2>
         ${entries.join("")}
         <p class="truthlens-related-publication-note">Related context only — this publication does not determine the verdict above.</p>
      </section>
   `;
}

function initializeScrollPositionShadows(scrollBody) {
   if (!scrollBody) return () => {};

   const tolerance = 2;
   const updateScrollPositionShadows = () => {
      const hasOverflow = scrollBody.scrollHeight - scrollBody.clientHeight > tolerance;
      const canScrollUp = hasOverflow && scrollBody.scrollTop > tolerance;
      const canScrollDown =
         hasOverflow &&
         scrollBody.scrollTop + scrollBody.clientHeight < scrollBody.scrollHeight - tolerance;

      scrollBody.classList.toggle("truthlens-can-scroll-up", canScrollUp);
      scrollBody.classList.toggle("truthlens-can-scroll-down", canScrollDown);
   };

   scrollBody.addEventListener("scroll", updateScrollPositionShadows, { passive: true });

   const resizeObserver = typeof ResizeObserver === "function"
      ? new ResizeObserver(updateScrollPositionShadows)
      : null;
   resizeObserver?.observe(scrollBody);

   updateScrollPositionShadows();
   const layoutFrame = requestAnimationFrame(updateScrollPositionShadows);

   return () => {
      cancelAnimationFrame(layoutFrame);
      resizeObserver?.disconnect();
      scrollBody.removeEventListener("scroll", updateScrollPositionShadows);
   };
}

function displayPublishedResultCard(claim, publication) {
   const organization = isRecord(publication.organization) ? publication.organization : {};
   const organizationName = nonblankText(organization.name);
   const publicProfileAvailable = organization.public_profile_available === true;
   const publicFactCheckAvailable = organization.public_fact_check_available === true;
   const baseUrl = communityBaseUrl();
   const slug = pathComponent(organization.slug);
   const publicationId = pathComponent(publication.fact_check_id);
   const profileUrl = publicProfileAvailable && baseUrl && slug ? `${baseUrl}/partners/${slug}` : null;
   const articleUrl =
      publicFactCheckAvailable && baseUrl && slug && publicationId
         ? `${baseUrl}/partners/${slug}/fact-checks/${publicationId}`
         : null;
   const logoUrl = publicProfileAvailable ? safeHttpUrl(organization.logo_url) : null;

   // The publication is authoritative; top-level values are legacy transport fallbacks.
   const verdict =
      nonblankText(publication.verdict) || nonblankText(claim.verdict) || nonblankText(claim.final_verdict);
   const supportedVerdict = ["FACT", "FAKE", "MISLEADING", "SATIRE", "UNVERIFIED"].includes(verdict);
   const ui = supportedVerdict
      ? getVerdictUI(verdict)
      : { class: "out-of-scope", icon: iconHelp, text: "Verdict unavailable" };
   const summary =
      nonblankText(publication.summary) || nonblankText(claim.summary) || "No published summary available.";
   const headline = nonblankText(publication.headline) || "Published fact-check";
   const identityText = escapeHtml(organizationName || "Organization attribution unavailable");
   const identityHTML = profileUrl
      ? `<a href="${escapeHtml(profileUrl)}" target="_blank" rel="noopener noreferrer">${identityText} ${iconExternal}</a>`
      : `<span>${identityText}</span>`;
   const initial = organizationName ? escapeHtml(Array.from(organizationName.trim())[0].toUpperCase()) : iconShield;

   const metadata = [];
   if (nonblankText(publication.published_at)) {
      const publishedAt = new Date(publication.published_at);
      if (!Number.isNaN(publishedAt.getTime())) {
         const dateText = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" }).format(
            publishedAt,
         );
         metadata.push(
            `<time datetime="${escapeHtml(publishedAt.toISOString())}">Published ${escapeHtml(dateText)} (UTC)</time>`,
         );
      }
   }
   if (Number.isInteger(publication.version) && publication.version > 0) {
      metadata.push(`<span>Article v${escapeHtml(publication.version)}</span>`);
   }
   const revisionLabels = {
      INITIAL: "Initial publication",
      EDITORIAL_REVISION: "Editorial revision",
      FACTUAL_CORRECTION: "Factual correction",
   };
   if (typeof publication.revision_kind === "string" && Object.hasOwn(revisionLabels, publication.revision_kind)) {
      metadata.push(`<span>${escapeHtml(revisionLabels[publication.revision_kind])}</span>`);
   }

   const sources = Array.isArray(publication.sources)
      ? publication.sources
      : Array.isArray(claim.sources)
        ? claim.sources
        : claim.source_url
          ? [claim.source_url]
          : [];
   const sourcesHTML = compactSourcesHTML({
      sources,
      moreUrl: articleUrl,
      moreLabel: "full fact-check",
   });

   const card = document.createElement("div");
   card.id = "truthlens-result-card";
   card.className = `truthlens-card truthlens-result-card-shell truthlens-institutional-card verdict-${ui.class}`;
   card.setAttribute("role", "region");
   card.setAttribute("aria-label", "Published institutional fact-check");
   card.innerHTML = `
      <div class="truthlens-header">
         <div class="truthlens-title" style="color: ${ui.color || "#9ca3af"};">${iconShield} PUBLISHED FACT-CHECK</div>
         <button class="truthlens-close-btn" aria-label="Close fact-check">&times;</button>
      </div>
      <div class="truthlens-publication-body" role="region" aria-label="Published fact-check details" tabindex="0">
         <div class="truthlens-badge badge-${ui.class}" role="group" aria-label="Human factual verdict: ${escapeHtml(ui.text)}">${ui.icon} ${ui.text}</div>
         <h2 class="truthlens-publication-headline" title="${escapeHtml(headline)}" aria-label="${escapeHtml(headline)}">${escapeHtml(headline)}</h2>
         <section class="truthlens-summary-box truthlens-publication-summary">
            <h3 class="truthlens-summary-title">${iconShield} PUBLISHED SUMMARY</h3>
            <div class="truthlens-summary-text truthlens-publication-summary-scroll" role="region" aria-label="Published summary" tabindex="0"><p>${escapeHtml(summary)}</p></div>
         </section>
         <div class="truthlens-publication-partner">
            <div class="truthlens-partner-mark"><span>${initial}</span>${logoUrl ? `<img class="truthlens-organization-logo" data-truthlens-organization-logo hidden src="${escapeHtml(logoUrl)}" alt="" referrerpolicy="no-referrer">` : ""}</div>
            <div class="truthlens-partner-identity"><span class="truthlens-publication-label">Published by</span>${identityHTML}</div>
         </div>
         ${metadata.length ? `<div class="truthlens-publication-metadata">${metadata.join("")}</div>` : ""}
         ${sourcesHTML}
         ${articleUrl ? `<a ${publicReachAttributes(organization.slug, publication.fact_check_id, "EXTENSION_OFFICIAL_FACT_CHECK")} href="${escapeHtml(articleUrl)}" target="_blank" rel="noopener noreferrer" class="truthlens-primary-btn">Read Full Fact-Check ${iconExternal}</a>` : ""}
      </div>
   `;

   document.body.appendChild(card);
   initializeOrganizationLogos(card);
   const cleanupScrollShadows = initializeScrollPositionShadows(
      card.querySelector(".truthlens-publication-body"),
   );
   instrumentPublicPublicationLinks(card);
   void card.offsetWidth;
   setTimeout(() => card.classList.add("show"), 100);
   card.querySelector(".truthlens-close-btn").addEventListener("click", () => {
      card.classList.remove("show");
      setTimeout(() => {
         cleanupScrollShadows();
         card.remove();
      }, 300);
   });
}

export function displayResultCard(claim) {
   if (isPublishedInstitutionalResult(claim)) {
      displayPublishedResultCard(claim, claim.official_fact_check);
      return;
   }

   const {
      verdict,
      summary,
      confidence_score,
      thread_id,
      final_verdict,
      sources,
      source_url,
      source_type,
      resolution_source,
      score_context,
      adjudication_review,
   } = claim;
   const id = pathComponent(claim.claim_id || claim.id);
   const baseUrl = communityBaseUrl();
   const deepAnalysisUrl = baseUrl && id ? `${baseUrl}/analysis/${id}` : null;

   const displayVerdict = final_verdict || verdict || "UNVERIFIED";
   const ui = getVerdictUI(displayVerdict);
   const isAdjudicated = resolution_source === "ADJUDICATION" && Boolean(final_verdict);
   const isOutOfScope = displayVerdict === "OUT_OF_SCOPE";
   const confidenceValue = Number(confidence_score);
   const hasConfidence = Number.isFinite(confidenceValue);
   const confidenceLevel = hasConfidence ? getConfidenceLevel(confidenceValue) : "Unavailable";
   const adjudicationReview = isRecord(adjudication_review) ? adjudication_review : {};
   const decisionRationale = nonblankText(adjudicationReview.rationale);
   const reviewOrganization = isRecord(adjudicationReview.organization)
      ? adjudicationReview.organization
      : {};
   const reviewOrganizationName = nonblankText(reviewOrganization.name);

   const sourcesHTML =
      displayVerdict === "OUT_OF_SCOPE"
         ? ""
         : compactSourcesHTML({
              sources,
              sourceUrl: source_url,
              moreUrl: deepAnalysisUrl,
              moreLabel: "full report",
              showHeading: false,
              showDomain: true,
           });

   const confidenceHTML =
      isOutOfScope
         ? ""
         : isAdjudicated
           ? ""
           : hasConfidence
             ? `
            <div class="truthlens-confidence-container">
               <div class="truthlens-confidence-header">
                  <div class="truthlens-confidence-title">
                     ${iconActivity} AI CONFIDENCE
                  </div>
                  <span class="truthlens-confidence-level">${escapeHtml(confidenceLevel)}</span>
                  <div class="truthlens-confidence-value">${confidenceValue}%</div>
               </div>
               <div class="truthlens-confidence-bar">
                  <div class="truthlens-confidence-fill" style="width: ${Math.max(0, Math.min(100, confidenceValue))}%;"></div>
               </div>
               <div class="truthlens-score-context">
                  ${nonblankText(score_context)
                     ? escapeHtml(score_context)
                     : confidenceValue < 50
                       ? "Low confidence — human review recommended"
                       : "High confidence based on available data"}
               </div>
            </div>
         `
             : `
            <section class="truthlens-confidence-na" aria-label="AI confidence unavailable">
               <span class="truthlens-confidence-na-icon" aria-hidden="true">${iconHelp}</span>
               <div>
                  <strong>AI confidence unavailable</strong>
                  <p>No automated confidence score is available for this result.</p>
               </div>
            </section>
         `;

   const sourceTypeText = nonblankText(source_type);
   const sourceMetadataHTML = isOutOfScope
      ? ""
      : isAdjudicated
        ? `
           <div class="truthlens-result-source-meta" aria-label="Review provenance">
              ${reviewOrganizationName
                 ? `<div><strong>Reviewed by</strong><span>${escapeHtml(reviewOrganizationName)}</span></div>`
                 : `<div><strong>Partner Reviewed</strong></div>`}
           </div>
        `
        : sourceTypeText
          ? `
             <div class="truthlens-result-source-meta" aria-label="Source type">
                <div><strong>Source Type</strong><span>${escapeHtml(sourceTypeText)}</span></div>
             </div>
          `
          : "";

   const aiReminderHTML =
      shouldShowAiResultReminder({ isAdjudicated, isOutOfScope })
         ? `
         <aside class="truthlens-ai-reminder" aria-label="AI result reminder">
            <span class="truthlens-ai-reminder-icon" aria-hidden="true">i</span>
            <p>${escapeHtml(getAiResultReminderText(Boolean(sourcesHTML)))}</p>
         </aside>
      `
         : "";

   let primaryButtonHTML = "";
   let secondaryLinkHTML = "";

   const threadId = pathComponent(thread_id);
   const communityLink =
      baseUrl && threadId
         ? `${baseUrl}/thread/detail/${threadId}`
         : baseUrl && id
           ? `${baseUrl}/thread/create?claim_id=${id}`
           : null;
   const communityText = thread_id ? "View Community Discussion" : "Ask the Community";

   if (shouldShowResultActions(displayVerdict)) {
      if (displayVerdict === "UNVERIFIED") {
         primaryButtonHTML = communityLink
            ? `<a href='${escapeHtml(communityLink)}' target='_blank' rel='noopener noreferrer' class='truthlens-primary-btn'>${iconUsers} ${communityText}</a>`
            : "";
         secondaryLinkHTML = deepAnalysisUrl
            ? `<a href='${escapeHtml(deepAnalysisUrl)}' target='_blank' rel='noopener noreferrer' class='truthlens-dashboard-link'>View full report ${iconExternal}</a>`
            : "";
      } else {
         primaryButtonHTML = deepAnalysisUrl
            ? `<a href='${escapeHtml(deepAnalysisUrl)}' target='_blank' rel='noopener noreferrer' class='truthlens-primary-btn'>${iconSearch} View Full Report</a>`
            : "";
         secondaryLinkHTML = communityLink
            ? `<a href='${escapeHtml(communityLink)}' target='_blank' rel='noopener noreferrer' class='truthlens-dashboard-link'>${communityText} ${iconExternal}</a>`
            : "";
      }
   }

   const footerHTML =
      primaryButtonHTML || secondaryLinkHTML
         ? `
         <div class="truthlens-result-footer">
            ${primaryButtonHTML}
            ${secondaryLinkHTML}
         </div>
      `
         : "";

   const card = document.createElement("div");
   card.id = "truthlens-result-card";
   card.className = `truthlens-card truthlens-result-card-shell verdict-${ui.class}`;
   card.style.setProperty("--truthlens-verdict-accent", ui.accent);
   card.style.setProperty("--truthlens-verdict-ink", ui.ink);
   card.style.setProperty("--truthlens-verdict-tint", ui.tint);
   card.style.setProperty("--truthlens-verdict-chip", ui.chip);

   const verdictKicker = isAdjudicated ? "PARTNER VERDICT" : isOutOfScope ? "STATUS" : "VERDICT";
   const summaryHeading = isAdjudicated
      ? "DECISION RATIONALE"
      : isOutOfScope
        ? "WHAT THIS MEANS"
        : "AI SUMMARY";

   const outOfScopeGuidanceHTML = isOutOfScope
      ? `
         <section class="truthlens-context-guidance" aria-labelledby="truthlens-out-of-scope-guidance-title">
            <div id="truthlens-out-of-scope-guidance-title" class="truthlens-context-guidance-title">
               What to submit instead
            </div>
            <p>
               Submit a specific factual claim about a real person, organization, event, date, place,
               amount, action, or statement that can be checked against evidence.
            </p>
         </section>
      `
      : "";

   card.innerHTML = `
      <span class="truthlens-verdict-accent" aria-hidden="true"></span>

      <div class="truthlens-header">
         ${truthLensBrandHTML()}
         <button id="truthlens-close-btn" class="truthlens-close-btn" aria-label="Close verification result">&times;</button>
      </div>

      <div class="truthlens-result-body" role="region" aria-label="Verification result details" tabindex="0">
         <section class="truthlens-verdict-hero" aria-label="${escapeHtml(verdictKicker)}: ${escapeHtml(ui.text)}">
            <span class="truthlens-verdict-icon" aria-hidden="true">${ui.heroIcon || ui.icon}</span>
            <div class="truthlens-verdict-copy">
               <span class="truthlens-verdict-kicker">${escapeHtml(verdictKicker)}</span>
               <strong class="truthlens-verdict-label">${escapeHtml(ui.text)}</strong>
               <p class="truthlens-verdict-description">${escapeHtml(ui.description)}</p>
            </div>
         </section>

         <section class="truthlens-summary-box truthlens-result-summary">
            <div class="truthlens-summary-title">
               ${isAdjudicated ? `${iconShield} ` : ""}${summaryHeading}
            </div>
            <div class="truthlens-summary-text">${escapeHtml(
               isAdjudicated
                  ? decisionRationale || "This claim was reviewed by a TruthLens partner organization."
                  : summary || "No summary available.",
            )}</div>
         </section>

         ${confidenceHTML}
         ${sourcesHTML}
         ${outOfScopeGuidanceHTML}
         ${isOutOfScope ? "" : relatedPublicationsHTML(claim)}
         ${sourceMetadataHTML}
         ${aiReminderHTML}
      </div>

      ${footerHTML}
   `;

   document.body.appendChild(card);
   initializeOrganizationLogos(card);
   const cleanupScrollShadows = initializeScrollPositionShadows(
      card.querySelector(".truthlens-result-body"),
   );
   instrumentPublicPublicationLinks(card);
   void card.offsetWidth;
   setTimeout(() => card.classList.add("show"), 100);

   document.getElementById("truthlens-close-btn").addEventListener("click", () => {
      card.classList.remove("show");
      setTimeout(() => {
         cleanupScrollShadows();
         card.remove();
      }, 300);
   });
}

const verificationLoadingState = {
   claimId: null,
   canCancel: false,
   cancelRequested: false,
   lastStep: 1,
};

function updateVerificationStepPresentation(card, progress) {
   const numericStep = Number(progress?.step);
   if (Number.isInteger(numericStep) && numericStep >= 1 && numericStep <= 4) {
      verificationLoadingState.lastStep = Math.max(
         verificationLoadingState.lastStep,
         numericStep,
      );
   }

   const displayedStep = verificationLoadingState.lastStep;
   const isCancelling = progress?.phase === "CANCELLING";
   const isComplete = progress?.complete === true;

   card.querySelectorAll(".truthlens-loading-step").forEach((stepNode) => {
      const step = Number(stepNode.dataset.step);
      const marker = stepNode.querySelector(".truthlens-loading-step-marker");
      stepNode.classList.remove("is-complete", "is-active");
      stepNode.removeAttribute("aria-current");

      if (isComplete || step < displayedStep) {
         stepNode.classList.add("is-complete");
         if (marker) marker.textContent = "✓";
      } else if (step === displayedStep && !isCancelling) {
         stepNode.classList.add("is-active");
         stepNode.setAttribute("aria-current", "step");
         if (marker) marker.textContent = String(step);
      } else if (marker) {
         marker.textContent = String(step);
      }
   });

   card.classList.toggle("truthlens-loading-card--cancelling", isCancelling);
}

export function updateLoadingCard({
   claimId,
   progress,
   canCancel = false,
   cancelRequested = false,
   cancellationError = "",
} = {}) {
   const card = document.getElementById("truthlens-loading-card");
   if (!card) return;

   if (typeof claimId === "string" && claimId.trim()) {
      verificationLoadingState.claimId = claimId.trim();
   }
   verificationLoadingState.canCancel = Boolean(canCancel);
   verificationLoadingState.cancelRequested = Boolean(cancelRequested);

   const statusNode = card.querySelector(".truthlens-loading-status");
   if (statusNode && typeof progress?.label === "string" && progress.label.trim()) {
      statusNode.textContent = progress.label.trim();
   }

   updateVerificationStepPresentation(card, progress);

   const cancelButton = card.querySelector("#truthlens-loading-cancel-btn");
   if (cancelButton) {
      cancelButton.disabled =
         !verificationLoadingState.claimId ||
         !verificationLoadingState.canCancel ||
         verificationLoadingState.cancelRequested;
      cancelButton.textContent = verificationLoadingState.cancelRequested
         ? "Cancelling…"
         : "Cancel verification";
   }

   const errorNode = card.querySelector(".truthlens-loading-cancel-error");
   if (errorNode) {
      errorNode.textContent = cancellationError || "";
      errorNode.hidden = !cancellationError;
   }
}

function dismissLoadingCard() {
   const loadingCard = document.getElementById("truthlens-loading-card");
   if (!loadingCard) return;
   loadingCard.classList.remove("show");
   setTimeout(() => loadingCard.remove(), 300);
}

export function displayLoadingCard(customMsg = null) {
   document.querySelectorAll("#truthlens-error-card").forEach((errorCard) => {
      errorCard.remove();
   });
   document.getElementById("truthlens-loading-card")?.remove();

   verificationLoadingState.claimId = null;
   verificationLoadingState.canCancel = false;
   verificationLoadingState.cancelRequested = false;
   verificationLoadingState.lastStep = 1;

   const standaloneMessage =
      typeof customMsg === "string" && customMsg.trim()
         ? customMsg.trim()
         : null;

   const card = document.createElement("div");
   card.id = "truthlens-loading-card";
   card.className = "truthlens-card";
   card.setAttribute("role", "region");
   card.setAttribute(
      "aria-label",
      standaloneMessage ? "TruthLens analysis progress" : "TruthLens verification progress",
   );
   card.innerHTML = standaloneMessage
      ? `
      <button
         id="truthlens-load-close-btn"
         class="truthlens-close-btn"
         type="button"
         aria-label="Dismiss analysis status"
         title="Dismiss status. Analysis will continue."
      >&times;</button>

      <div class="truthlens-spinner" aria-hidden="true"></div>
      <div class="truthlens-loading-title">${escapeHtml(standaloneMessage)}</div>
      <div
         class="truthlens-loading-subtitle"
         role="status"
         aria-live="polite"
         aria-atomic="true"
      >This may take a moment.</div>
   `
      : `
      <button
         id="truthlens-load-close-btn"
         class="truthlens-close-btn"
         type="button"
         aria-label="Dismiss verification status"
         title="Dismiss status. Verification will continue."
      >&times;</button>

      <div class="truthlens-spinner" aria-hidden="true"></div>
      <div
         class="truthlens-loading-title truthlens-loading-status"
         role="status"
         aria-live="polite"
         aria-atomic="true"
      >Starting verification</div>

      <ol class="truthlens-loading-steps" aria-label="Verification progress">
         <li class="truthlens-loading-step is-active" data-step="1" aria-current="step">
            <span class="truthlens-loading-step-marker" aria-hidden="true">1</span>
            <span>Analyze</span>
         </li>
         <li class="truthlens-loading-step" data-step="2">
            <span class="truthlens-loading-step-marker" aria-hidden="true">2</span>
            <span>Find sources</span>
         </li>
         <li class="truthlens-loading-step" data-step="3">
            <span class="truthlens-loading-step-marker" aria-hidden="true">3</span>
            <span>Review</span>
         </li>
         <li class="truthlens-loading-step" data-step="4">
            <span class="truthlens-loading-step-marker" aria-hidden="true">4</span>
            <span>Finalize</span>
         </li>
      </ol>

      <button
         id="truthlens-loading-cancel-btn"
         class="truthlens-loading-cancel-btn"
         type="button"
         disabled
      >Cancel verification</button>
      <p class="truthlens-loading-cancel-error" role="alert" hidden></p>
   `;
   document.body.appendChild(card);
   void card.offsetWidth;
   setTimeout(() => card.classList.add("show"), 100);

   card.querySelector("#truthlens-load-close-btn").addEventListener("click", () => {
      dismissLoadingCard();
   });

   const cancelButton = card.querySelector("#truthlens-loading-cancel-btn");
   cancelButton?.addEventListener("click", () => {
      if (
         !verificationLoadingState.claimId ||
         !verificationLoadingState.canCancel ||
         verificationLoadingState.cancelRequested
      ) {
         return;
      }

      verificationLoadingState.cancelRequested = true;
      updateLoadingCard({
         claimId: verificationLoadingState.claimId,
         canCancel: false,
         cancelRequested: true,
         progress: {
            phase: "CANCELLING",
            label: "Stopping verification",
            step: null,
            total_steps: 4,
         },
      });

      chrome.runtime.sendMessage(
         {
            type: "CANCEL_VERIFICATION",
            claimId: verificationLoadingState.claimId,
         },
         (response) => {
            if (chrome.runtime.lastError || !response?.accepted) {
               verificationLoadingState.cancelRequested = false;
               updateLoadingCard({
                  claimId: verificationLoadingState.claimId,
                  canCancel: true,
                  cancelRequested: false,
                  cancellationError:
                     response?.error ||
                     "Couldn't cancel yet. Verification is still running.",
               });
            }
         },
      );
   });
}

export function displayDeepfakeResultCard(data) {
   const probability = Number(data?.ai_probability);
   const percentage = Number.isFinite(probability)
      ? Math.max(0, Math.min(100, Math.round(probability * 100)))
      : null;
   const hasSignalDecision = typeof data?.is_fake === "boolean";
   const detected = data?.is_fake === true;
   const summary = nonblankText(data?.summary) || "No detailed AI analysis is available.";
   const signalLabel = !hasSignalDecision
      ? "AI-generation signal result unavailable"
      : detected
        ? "AI-generation signals detected"
        : "No strong AI-generation signals detected";
   const signalClass = !hasSignalDecision ? "neutral" : detected ? "detected" : "clear";

   const card = document.createElement("div");
   card.id = "truthlens-result-card";
   card.className = "truthlens-card truthlens-result-card-shell truthlens-media-analysis-card";
   card.setAttribute("role", "region");
   card.setAttribute("aria-label", "AI image analysis result");

   card.innerHTML = `
      <div class="truthlens-header">
         <div class="truthlens-title truthlens-media-analysis-title">
            ${iconSparkles} AI IMAGE CHECK
         </div>
         <button class="truthlens-close-btn" aria-label="Close AI image analysis">&times;</button>
      </div>

      <div class="truthlens-result-body" role="region" aria-label="AI image analysis details" tabindex="0">
         <section class="truthlens-media-intro" aria-labelledby="truthlens-media-signal-title">
            <span class="truthlens-media-kicker">Automated image analysis</span>
            <div class="truthlens-media-signal truthlens-media-signal--${signalClass}">
               <span class="truthlens-media-signal-icon" aria-hidden="true">
                  ${detected ? iconAlert : iconHelp}
               </span>
               <strong id="truthlens-media-signal-title">${signalLabel}</strong>
            </div>
            <p>This is an automated estimate, not proof that the image is AI-generated or authentic.</p>
         </section>

         <section class="truthlens-media-likelihood" aria-labelledby="truthlens-media-likelihood-title">
            <div class="truthlens-media-likelihood-heading">
               <span id="truthlens-media-likelihood-title">Estimated AI-generation likelihood</span>
               <strong>${percentage === null ? "Unavailable" : `${percentage}%`}</strong>
            </div>
            <div class="truthlens-media-likelihood-bar" aria-hidden="true">
               <span
                  class="truthlens-media-likelihood-fill truthlens-media-likelihood-fill--${signalClass}"
                  style="width: ${percentage ?? 0}%;"
               ></span>
            </div>
         </section>

         <section class="truthlens-summary-box truthlens-media-explanation" aria-labelledby="truthlens-media-explanation-title">
            <div id="truthlens-media-explanation-title" class="truthlens-summary-title">
               ${iconSparkles} AI ANALYSIS
            </div>
            <div class="truthlens-summary-text">${escapeHtml(summary)}</div>
         </section>

         <aside class="truthlens-media-caveat">
            <span aria-hidden="true">${iconHelp}</span>
            <p>
               Automated detection can miss sophisticated edits or flag genuine images. Use provenance,
               original files, and corroborating evidence before drawing a conclusion.
            </p>
         </aside>
      </div>
   `;

   document.body.appendChild(card);
   const cleanupScrollShadows = initializeScrollPositionShadows(card.querySelector(".truthlens-result-body"));
   void card.offsetWidth;
   setTimeout(() => card.classList.add("show"), 100);

   card.querySelector(".truthlens-close-btn").addEventListener("click", () => {
      card.classList.remove("show");
      setTimeout(() => {
         cleanupScrollShadows();
         card.remove();
      }, 300);
   });
}

export function removeLoadingCard({ waitForRemoval = false } = {}) {
   state.isAnalyzing = false;
   verificationLoadingState.claimId = null;
   verificationLoadingState.canCancel = false;
   verificationLoadingState.cancelRequested = false;
   verificationLoadingState.lastStep = 1;

   const loadingCard = document.getElementById("truthlens-loading-card");
   if (!loadingCard) {
      return waitForRemoval ? Promise.resolve() : undefined;
   }

   loadingCard.classList.remove("show");

   const removal = new Promise((resolve) => {
      let finished = false;

      const finishRemoval = () => {
         if (finished) return;
         finished = true;
         loadingCard.removeEventListener("transitionend", handleTransitionEnd);
         if (loadingCard.isConnected) loadingCard.remove();
         resolve();
      };

      const handleTransitionEnd = (event) => {
         if (
            event.target === loadingCard &&
            (event.propertyName === "opacity" || event.propertyName === "transform")
         ) {
            finishRemoval();
         }
      };

      loadingCard.addEventListener("transitionend", handleTransitionEnd);
      setTimeout(finishRemoval, 450);
   });

   return waitForRemoval ? removal : undefined;
}

function displayNeedsContextCard(message) {
   document.querySelectorAll("#truthlens-error-card").forEach((errorCard) => {
      errorCard.remove();
   });

   const card = document.createElement("div");
   card.id = "truthlens-error-card";
   card.className =
      "truthlens-card truthlens-result-card-shell truthlens-non-conclusion-card truthlens-needs-context-card";
   card.style.setProperty("--truthlens-verdict-accent", "#6366f1");
   card.style.setProperty("--truthlens-verdict-ink", "#3730a3");
   card.style.setProperty("--truthlens-verdict-tint", "#eef2ff");
   card.style.setProperty("--truthlens-verdict-chip", "#4f46e5");

   card.innerHTML = `
      <span class="truthlens-verdict-accent" aria-hidden="true"></span>

      <div class="truthlens-header">
         ${truthLensBrandHTML()}
         <button
            type="button"
            id="truthlens-error-close-btn"
            class="truthlens-close-btn"
            aria-label="Dismiss more context notice"
            title="Dismiss"
         >
            &times;
         </button>
      </div>

      <div
         class="truthlens-result-body"
         role="status"
         aria-label="More context needed"
         tabindex="0"
      >
         <section class="truthlens-verdict-hero" aria-label="More context needed">
            <span class="truthlens-verdict-icon" aria-hidden="true">${iconHelp}</span>
            <div class="truthlens-verdict-copy">
               <span class="truthlens-verdict-kicker">MORE CONTEXT</span>
               <strong class="truthlens-verdict-label">More context needed</strong>
               <p class="truthlens-verdict-description">
                  TruthLens needs more detail before it can reliably identify the factual claim.
               </p>
            </div>
         </section>

         <section class="truthlens-summary-box truthlens-result-summary">
            <div class="truthlens-summary-title">
               WHAT THIS MEANS
            </div>
            <div class="truthlens-summary-text">${escapeHtml(
               nonblankText(message) ||
                  "TruthLens cannot reliably identify the exact factual claim yet.",
            )}</div>
         </section>

         <section class="truthlens-context-guidance" aria-labelledby="truthlens-context-guidance-title">
            <div id="truthlens-context-guidance-title" class="truthlens-context-guidance-title">
               What to add
            </div>
            <p>
               Add identifying details such as the full person or organization name and, when relevant,
               the event, amount, date, or location.
            </p>
         </section>

         <aside class="truthlens-terminal-note">
            <span aria-hidden="true">${iconShield}</span>
            <p>
               Verification stopped before evidence retrieval so TruthLens would not guess what the claim meant.
            </p>
         </aside>
      </div>
   `;

   document.body.appendChild(card);
   const cleanupScrollShadows = initializeScrollPositionShadows(
      card.querySelector(".truthlens-result-body"),
   );
   void card.offsetWidth;
   const showTimer = setTimeout(() => card.classList.add("show"), 100);

   card.querySelector("#truthlens-error-close-btn").addEventListener("click", () => {
      clearTimeout(showTimer);
      card.classList.remove("show");
      setTimeout(() => {
         cleanupScrollShadows();
         card.remove();
      }, 300);
   });
}

export function displayErrorCard(message, { kind = "service" } = {}) {
   if (kind === "needs_context") {
      displayNeedsContextCard(message);
      return;
   }

   const presentation = {
      security_threat: {
         badge: "SECURITY ALERT",
         heading: "URL blocked",
         footer: "No analysis was started because this URL was blocked before content extraction.",
      },
      input: {
         badge: "INPUT ISSUE",
         heading: "Check submitted content",
         footer: "No analysis was started. Correct the input before trying again.",
      },
      auth: {
         badge: "SESSION ISSUE",
         heading: "Sign in required",
         footer: "Restore your TruthLens session before starting another verification.",
      },
      permission: {
         badge: "ACCESS ISSUE",
         heading: "Verification unavailable",
         footer: "Your current account cannot perform this verification.",
      },
      not_found: {
         badge: "RESULT UNAVAILABLE",
         heading: "Verification unavailable",
         footer: "Start a new scan if you still want to verify this content.",
      },
      conflict: {
         badge: "RESULT UPDATED",
         heading: "Verification changed",
         footer: "Start a new scan to work from the latest state.",
      },
      rate_limit: {
         badge: "RATE LIMIT",
         heading: "Too many requests",
         footer: "Wait briefly before starting another verification.",
      },
      timeout: {
         badge: "TIMEOUT",
         heading: "Verification timed out",
         footer: "No verdict was generated. You can start a new scan when ready.",
      },
      network: {
         badge: "CONNECTION ISSUE",
         heading: "TruthLens unreachable",
         footer: "Check your connection before trying another verification.",
      },
      cancelled: {
         badge: "CANCELLED",
         heading: "Verification cancelled",
         footer: "No verdict was generated. Start a new scan if you still want to verify this content.",
      },
      needs_context: {
         badge: "MORE CONTEXT",
         heading: "More context needed",
         footer: "Verification stopped before evidence retrieval so TruthLens would not guess what the claim meant.",
      },
      unsupported: {
         badge: "NO CONCLUSION",
         heading: "No supported conclusion",
         footer: "TruthLens completed the check but could not support an automated verdict.",
      },
      service: {
         badge: "SERVICE ISSUE",
         heading: "Analysis unavailable",
         footer: "No verdict was generated. Try again when the service is available.",
      },
   }[kind] || {
      badge: "SERVICE ISSUE",
      heading: "Analysis unavailable",
      footer: "No verdict was generated. Start a new scan to try again.",
   };
   const badgeLabel = presentation.badge;
   const heading = presentation.heading;
   const footer = presentation.footer;
   const isNeedsContext = kind === "needs_context";
   const isCancelled = kind === "cancelled";
   const badgeBackground = isNeedsContext
      ? "#eef2ff"
      : isCancelled
        ? "#f1f5f9"
        : "#fef2f2";
   const badgeColor = isNeedsContext
      ? "#4338ca"
      : isCancelled
        ? "#475569"
        : "#b91c1c";
   const iconBackground = isNeedsContext
      ? "#eef2ff"
      : isCancelled
        ? "#f1f5f9"
        : "#fef2f2";
   const iconColor = isNeedsContext
      ? "#4f46e5"
      : isCancelled
        ? "#64748b"
        : "#dc2626";
   const statusIcon = isNeedsContext ? iconHelp : isCancelled ? iconX : iconAlert;
   document.querySelectorAll("#truthlens-error-card").forEach((errorCard) => {
      errorCard.remove();
   });

   const card = document.createElement("div");
   card.id = "truthlens-error-card";
   card.className = "truthlens-card";
   card.innerHTML = `
      <div class="truthlens-header" style="align-items: center; gap: 12px;">
         <div style="display: flex; align-items: center; gap: 8px; min-width: 0;">
            <strong class="truthlens-title" style="color: #111827;">TRUTHLENS</strong>
            <span
               style="
                  display: inline-flex;
                  align-items: center;
                  padding: 3px 7px;
                  border-radius: 999px;
                  background: ${badgeBackground};
                  color: ${badgeColor};
                  font-size: 9px;
                  font-weight: 700;
                  letter-spacing: 0.06em;
                  line-height: 1.2;
                  white-space: nowrap;
               "
            >
               ${escapeHtml(badgeLabel)}
            </span>
         </div>

         <button
            type="button"
            id="truthlens-error-close-btn"
            class="truthlens-close-btn"
            aria-label="${isCancelled ? "Dismiss cancellation notice" : "Dismiss error"}"
            title="Dismiss"
            style="
               flex-shrink: 0;
               width: 28px;
               height: 28px;
               display: inline-flex;
               align-items: center;
               justify-content: center;
               border-radius: 8px;
            "
         >
            &times;
         </button>
      </div>

      <div
         class="truthlens-error"
         role="${isCancelled ? "status" : "alert"}"
         style="
            display: flex;
            align-items: flex-start;
            gap: 12px;
            margin-top: 14px;
         "
      >
         <div
            aria-hidden="true"
            style="
               width: 36px;
               height: 36px;
               flex: 0 0 36px;
               display: inline-flex;
               align-items: center;
               justify-content: center;
               border-radius: 10px;
               background: ${iconBackground};
               color: ${iconColor};
            "
         >
            ${statusIcon}
         </div>

         <div style="min-width: 0; flex: 1;">
            <div
               style="
                  margin-bottom: 4px;
                  color: #111827;
                  font-size: 14px;
                  font-weight: 700;
                  line-height: 1.35;
               "
            >
               ${escapeHtml(heading)}
            </div>

            <div
               class="truthlens-error-text"
               style="
                  color: #4b5563;
                  font-size: 13px;
                  line-height: 1.45;
                  overflow-wrap: anywhere;
               "
            >
               ${escapeHtml(message)}
            </div>

            <div
               style="
                  display: flex;
                  align-items: flex-start;
                  gap: 6px;
                  margin-top: 10px;
                  padding-top: 9px;
                  border-top: 1px solid #f3f4f6;
                  color: #6b7280;
                  font-size: 11px;
                  line-height: 1.4;
               "
            >
               <span
                  aria-hidden="true"
                  style="
                     display: inline-flex;
                     align-items: center;
                     flex-shrink: 0;
                     margin-top: 1px;
                     color: #6b7280;
                  "
               >
                  ${iconShield}
               </span>
               <span>${escapeHtml(footer)}</span>
            </div>
         </div>
      </div>
   `;

   document.body.appendChild(card);

   const showTimer = setTimeout(() => card.classList.add("show"), 100);

   card.querySelector("#truthlens-error-close-btn").addEventListener("click", () => {
      clearTimeout(showTimer);
      card.classList.remove("show");
      setTimeout(() => card.remove(), 300);
   });
}

export function successCard(message) {
   const card = document.createElement("div");
   card.id = "truthlens-success-card";
   card.className = "truthlens-card";
   card.innerHTML = `
      <div class="truthlens-header">
         <strong class="truthlens-title">TruthLens</strong>
      </div>
      <div class="truthlens-success">
         <div class="truthlens-success-icon">✓</div>
         <div class="truthlens-success-text">${message}</div>
      </div>
   `;
   document.body.appendChild(card);
   setTimeout(() => card.classList.add("show"), 100);
   setTimeout(() => {
      card.classList.remove("show");
      setTimeout(() => card.remove(), 300);
   });
}


