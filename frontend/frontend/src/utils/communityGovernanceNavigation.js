// Keep policy links and the review destination consistent across Community pages.
export const ACCOUNT_ACTION_ANCHOR = "account-action";

export function ruleAnchorId(code) {
   const value = String(code ?? "").trim().toLowerCase();
   return /^[a-z0-9]+(?:[_-][a-z0-9]+)*$/.test(value)
      ? `rule-${value.replaceAll("_", "-")}`
      : "";
}

export function normalizePolicyHash(hash) {
   if (!hash || !hash.startsWith("#")) return "";
   try {
      const id = decodeURIComponent(hash.slice(1));
      return id.toLowerCase().startsWith("rule-")
         ? ruleAnchorId(id.slice(5))
         : id;
   } catch {
      return "";
   }
}

export function policyHref(version, violationCode) {
   const selected = String(version ?? "").trim();
   const query = selected ? `?version=${encodeURIComponent(selected)}` : "";
   const anchor = ruleAnchorId(violationCode);
   return `/community-guidelines${query}${anchor ? `#${anchor}` : ""}`;
}

export function accountDecisionHref(decisionId, { review = false } = {}) {
   if (!decisionId) return "/community-standing";
   return `/community/moderation/outcomes/${encodeURIComponent(decisionId)}${review ? `#${ACCOUNT_ACTION_ANCHOR}` : ""}`;
}

export function policyLoadErrorKind(status, requestedVersion) {
   return status === 404 && requestedVersion ? "version_unavailable" : "load_failed";
}

// Sections are supplied in document order; the last section above the reading line wins.
export function activePolicySection(sections, readingLine = 120, nearBottom = false) {
   if (!sections.length) return "";
   if (nearBottom) return sections[sections.length - 1].id;
   let active = sections[0].id;
   for (const section of sections) {
      if (section.top > readingLine) break;
      active = section.id;
   }
   return active;
}

// Display only an explicit, recognized access state; missing data is not full access.
export function communityAccessLabel(access) {
   switch (access?.status) {
      case "FULL_ACCESS":
         return access.can_contribute === true ? "Full access" : null;
      case "TEMPORARILY_RESTRICTED":
         return access.can_contribute === false ? "Temporarily restricted" : null;
      case "INDEFINITELY_RESTRICTED":
         return access.can_contribute === false ? "Restricted — no automatic end date" : null;
      default:
         return null;
   }
}

export function communityActionSubject(action) {
   return action === "WARNING" ? "warning" : "restriction";
}

export function communityReviewLabel(review, action) {
   if (!review) return null;
   const subject = communityActionSubject(action);
   if (review.outcome === "UPHELD") return `The ${subject} was kept`;
   if (review.outcome === "REVERSED") return `The ${subject} was overturned`;
   if (review.status === "SUBMITTED") return "Review requested";
   if (review.status === "UNDER_REVIEW") return "Under review";
   if (review.status === "MOOT") return "Review closed because the original content removal was overturned";
   return review.status_label || "Review status unavailable";
}
