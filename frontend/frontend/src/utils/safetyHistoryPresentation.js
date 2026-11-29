// Safety records use their actual resource type, not their domain, for display.
export function safetyResourceLabel(event) {
   if (event?.domain !== "SAFETY") return null;
   if (event.resource?.type === "MODERATION_CASE") return "Safety case";
   if (event.resource?.type === "USER_ACCOUNT") return "User account";
   return null;
}

export function safetyPersonalAuthorityLabel(event) {
   return event?.domain === "SAFETY" && event.authority?.scope === "PERSONAL"
      ? "Personal (user request)"
      : null;
}

const ACCOUNT_ACTIONS = new Set([
   "COMMUNITY_WARNING_ISSUED", "COMMUNITY_RESTRICTION_ISSUED",
   "COMMUNITY_ENFORCEMENT_REVIEW_SUBMITTED", "COMMUNITY_ENFORCEMENT_REVIEW_STARTED",
   "COMMUNITY_ENFORCEMENT_UPHELD", "COMMUNITY_ENFORCEMENT_REVERSED",
   "COMMUNITY_ENFORCEMENT_BASIS_REVERSED", "COMMUNITY_RESTRICTION_LIFTED",
   "COMMUNITY_RESTRICTION_SUPERSEDED",
]);
const CONTENT_ACTIONS = new Set([
   "SAFETY_CASE_CLAIMED", "SAFETY_CASE_RELEASED", "SAFETY_CASE_ESCALATED",
   "SAFETY_DISMISSED", "SAFETY_CONTENT_REMOVED",
]);

export function safetyActionCategory(event) {
   if (event?.domain !== "SAFETY") return null;
   if (ACCOUNT_ACTIONS.has(event.action_type)) return "Account Enforcement";
   if (CONTENT_ACTIONS.has(event.action_type)) return "Content Moderation";
   return null;
}
