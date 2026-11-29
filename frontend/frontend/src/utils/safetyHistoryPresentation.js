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
