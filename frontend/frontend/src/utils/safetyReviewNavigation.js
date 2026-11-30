// UI-only labels and URL conventions for Platform Safety. Stored values remain unchanged.
export const CONTENT_TYPES = {
   THREAD: "Discussion",
   COMMENT: "Comment",
   EVIDENCE: "Evidence",
   PARTNER_POST: "Partner post or article",
   PARTNER_COMMENT: "Partner publication comment",
};

export const CASE_STATUS_LABELS = {
   OPEN: "Awaiting review",
   IN_REVIEW: "In review",
   ESCALATED: "Escalated",
   REOPENED: "Reopened",
   RESOLVED: "Resolved",
   CANCELLED: "Cancelled",
};

const CONTENT_TYPE_ICONS = {
   THREAD: "messages-square",
   COMMENT: "message-square",
   EVIDENCE: "file-text",
   PARTNER_POST: "file-text",
   PARTNER_COMMENT: "message-square",
};

export function safetyContentIcon(type) {
   return Object.hasOwn(CONTENT_TYPE_ICONS, type) ? CONTENT_TYPE_ICONS[type] : null;
}

export function safetyContentLabel(type) {
   return Object.hasOwn(CONTENT_TYPES, type) ? CONTENT_TYPES[type] : "Content";
}

export function safetyCaseStatusLabel(status, removalReviewRequested = false) {
   if (status === "REOPENED" && removalReviewRequested) return "Review requested";
   return Object.hasOwn(CASE_STATUS_LABELS, status) ? CASE_STATUS_LABELS[status] : "Status unavailable";
}

export function safetyRoute(params) {
   const caseId = params.get("case") || null;
   return {
      view: caseId || params.get("view") !== "accounts" ? "content" : "accounts",
      caseId,
   };
}

export function safetyViewParams(view) {
   return new URLSearchParams({ view: view === "accounts" ? "accounts" : "content" });
}

export function safetyCaseParams(params, caseId) {
   const next = new URLSearchParams(params);
   next.set("view", "content");
   if (caseId) {
      if (next.get("case") !== String(caseId)) next.delete("source");
      next.set("case", String(caseId));
   } else {
      next.delete("case");
      next.delete("source");
   }
   return next;
}

export function isPartnerSafetyTarget(type) {
   return type === "PARTNER_POST" || type === "PARTNER_COMMENT";
}

export function partnerSafetyReversalLabel(type) {
   return isPartnerSafetyTarget(type) ? "Removal reversed" : "Content restored";
}
