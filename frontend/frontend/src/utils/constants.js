/**
 * Constants: constants.js
 * ══════════════════════════════════════════════════════════════════
 * Centralized configuration and constants used across the application.
 * Includes verdict configurations, options, and other shared constants.
 *
 * This eliminates duplication and makes updates easier—change once, updates everywhere.
 */

// ── Verdict Options ──
// Valid verdict values used throughout the app
export const VERDICT_OPTIONS = ["FACT", "FAKE", "MISLEADING", "SATIRE", "UNVERIFIED", "OUT_OF_SCOPE", "PENDING"];

// ── Thread Status Options ──
// Valid thread/moderation lifecycle states
export const STATUS_OPTIONS = ["OPEN", "CLOSED", "REJECTED", "PENDING"];

// ── Verdict Configuration ──
// Maps each verdict type to its visual properties (color, background, label)
// Used in Dashboard, CommunityFeed, and ThreadDetailPage
export const VERDICT_CONFIG = {
   FACT: {
      color: "var(--verdict-fact-text)",
      bg: "var(--verdict-fact-bg)",
      border: "var(--verdict-fact-border)",
      label: "Fact",
      desc: "This claim has been confirmed by trusted sources.",
      icon: "check-circle",
   },
   FAKE: {
      color: "var(--verdict-fake-text)",
      bg: "var(--verdict-fake-bg)",
      border: "var(--verdict-fake-border)",
      label: "Fake",
      desc: "This claim has been debunked.",
      icon: "x-circle",
   },
   MISLEADING: {
      color: "var(--verdict-misleading-text)",
      bg: "var(--verdict-misleading-bg)",
      border: "var(--verdict-misleading-border)",
      label: "Misleading",
      desc: "This claim contains partial truths but lacks context.",
      icon: "alert-triangle",
   },
   SATIRE: {
      color: "var(--verdict-satire-text)",
      bg: "var(--verdict-satire-bg)",
      border: "var(--verdict-satire-border)",
      label: "Satire",
      desc: "This is satire or parody content.",
      icon: "wand",
   },
   UNVERIFIED: {
      color: "var(--verdict-unverified-text)",
      bg: "var(--verdict-unverified-bg)",
      border: "var(--verdict-unverified-border)",
      label: "Unverified",
      desc: "Insufficient evidence to confirm or deny.",
      icon: "help-circle",
   },
   OUT_OF_SCOPE: {
      color: "var(--verdict-outofscope-text)",
      bg: "var(--verdict-outofscope-bg)",
      border: "var(--verdict-outofscope-border)",
      label: "Out of Scope",
      desc: "This claim is outside the scope of our analysis.",
      icon: "x-octagon",
   },
   PENDING: {
      color: "var(--text-muted)",
      bg: "var(--bg-subtle)",
      border: "var(--border-default)",
      label: "Pending",
      desc: "Analysis in progress...",
      icon: "clock",
   },
};

// ── API Configuration ──
// Centralized API base URL (easily switch between environments)
export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api";
export const NOTIFICATION_SSE_ENABLED =
   String(import.meta.env.VITE_NOTIFICATION_SSE_ENABLED || "false").toLowerCase() === "true";

// Common API endpoints (relative paths)
export const API_ENDPOINTS = {
   PUBLIC_LANDING_PAGE: "landing-page/",
   PUBLIC_LANDING_PAGE_MEDIA: (version, slot, width) => `landing-page/media/${version}/${slot}/${width}/`,
   MANAGEMENT_LANDING_PAGE_MEDIA: (slot) => `management/content/landing-page/media/${slot}/`,
   MANAGEMENT_LANDING_PAGE_ORIGINAL: (slot, id) => `management/content/landing-page/media/${slot}/${id}/original/`,
   MANAGEMENT_LANDING_PAGE_VARIANT: (slot, id, width) => `management/content/landing-page/media/${slot}/${id}/${width}/`,
   MANAGEMENT_LANDING_PAGE: "management/content/landing-page/",
   MANAGEMENT_LANDING_PAGE_PUBLISH: "management/content/landing-page/publish/",
   // Management Console governance
   MANAGEMENT_OVERVIEW: "management/overview/",
   MANAGEMENT_PLATFORM_STAFF: "management/platform-staff/",
   MANAGEMENT_PLATFORM_STAFF_INVITATIONS: "management/platform-staff/invitations/",
   MANAGEMENT_PLATFORM_STAFF_INVITATION_RESEND: (invitationId) =>
      `management/platform-staff/invitations/${encodeURIComponent(invitationId)}/resend/`,
   MANAGEMENT_PLATFORM_STAFF_INVITATION_CANCEL: (invitationId) =>
      `management/platform-staff/invitations/${encodeURIComponent(invitationId)}/cancel/`,
   MANAGEMENT_PLATFORM_STAFF_DETAIL: (userId) =>
      `management/platform-staff/${encodeURIComponent(userId)}/`,
   PLATFORM_STAFF_INVITATION_DETAIL: (token) =>
      `platform-staff-invitations/${encodeURIComponent(token)}/`,
   PLATFORM_STAFF_INVITATION_ACCEPT: (token) =>
      `platform-staff-invitations/${encodeURIComponent(token)}/accept/`,
   MANAGEMENT_PIPELINE_OVERVIEW: "management/pipeline/overview/",
   MANAGEMENT_PIPELINE_RUNS: "management/pipeline/runs/",
   MANAGEMENT_PIPELINE_RUN_DETAIL: (runId) =>
      `management/pipeline/runs/${encodeURIComponent(runId)}/`,
   PARTNERSHIP_APPLICATION: "partnership-applications/",
   MANAGEMENT_PARTNERSHIP_APPLICATIONS: "management/partnership-applications/",
   MANAGEMENT_PARTNERSHIP_APPLICATION_DETAIL: (applicationId) =>
      `management/partnership-applications/${encodeURIComponent(applicationId)}/`,
   MANAGEMENT_PARTNERSHIP_APPLICATION_REVIEW: (applicationId) =>
      `management/partnership-applications/${encodeURIComponent(applicationId)}/review/`,
   MANAGEMENT_PARTNERSHIP_APPLICATION_APPROVE: (applicationId) =>
      `management/partnership-applications/${encodeURIComponent(applicationId)}/approve/`,
   MANAGEMENT_PARTNERSHIP_APPLICATION_REJECT: (applicationId) =>
      `management/partnership-applications/${encodeURIComponent(applicationId)}/reject/`,
   MANAGEMENT_ORGANIZATIONS: "management/organizations/",
   MANAGEMENT_ORGANIZATION_DETAIL: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/`,
   MANAGEMENT_ORGANIZATION_PLATFORM_TRUST: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/platform-trust/`,
   MANAGEMENT_ORGANIZATION_GOVERNANCE_CONTACT: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/governance-contact/`,
   MANAGEMENT_ORGANIZATION_GOVERNANCE_OUT_OF_BAND: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/governance-notices/fallback/out-of-band/`,
   MANAGEMENT_ORGANIZATION_GOVERNANCE_NOTICE_RETRY: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/governance-notices/retry/`,
   MANAGEMENT_GOVERNANCE_RECONSIDERATION_REVIEW: (organizationId, reconsiderationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/reconsiderations/${encodeURIComponent(reconsiderationId)}/review/`,
   MANAGEMENT_GOVERNANCE_RECONSIDERATION_RESOLVE: (organizationId, reconsiderationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/reconsiderations/${encodeURIComponent(reconsiderationId)}/resolve/`,
   GOVERNANCE_NOTICE_DETAIL: (noticeId) =>
      `governance/notices/${encodeURIComponent(noticeId)}/`,
   GOVERNANCE_NOTICE_VIEWED: (noticeId) =>
      `governance/notices/${encodeURIComponent(noticeId)}/viewed/`,
   GOVERNANCE_NOTICE_RECONSIDERATION: (noticeId) =>
      `governance/notices/${encodeURIComponent(noticeId)}/reconsideration/`,
   MANAGEMENT_ORGANIZATION_VERIFY: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/verification/verify/`,
   MANAGEMENT_ORGANIZATION_REJECT_VERIFICATION: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/verification/reject/`,
   MANAGEMENT_ORGANIZATION_ACTIVATE_PARTNERSHIP: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/partnership/activate/`,
   MANAGEMENT_ORGANIZATION_SUSPEND_PARTNERSHIP: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/partnership/suspend/`,
   MANAGEMENT_ORGANIZATION_REINSTATE_PARTNERSHIP: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/partnership/reinstate/`,
   MANAGEMENT_ORGANIZATION_CANCEL_FACTUAL_CORRECTION_FOR_RETIREMENT: (
      organizationId,
      correctionRequestId,
   ) =>
      `management/organizations/${encodeURIComponent(organizationId)}/factual-corrections/${encodeURIComponent(correctionRequestId)}/cancel-for-retirement/`,
   MANAGEMENT_ORGANIZATION_END_PARTNERSHIP: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/partnership/end/`,
   ORGANIZATION_VERIFICATION_SCOPE: (organizationId) =>
      `organizations/${encodeURIComponent(organizationId)}/verification-scope/`,
   MANAGEMENT_PRIMARY_ADMIN_PROVISION: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/primary-admin/`,
   MANAGEMENT_PRIMARY_ADMIN_RESEND: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/primary-admin/resend/`,
   MANAGEMENT_PRIMARY_ADMIN_CANCEL: (organizationId) =>
      `management/organizations/${encodeURIComponent(organizationId)}/primary-admin/cancel/`,
   MANAGEMENT_GOVERNANCE_AUDIT: "management/audit/",
   MANAGEMENT_GOVERNANCE_AUDIT_DETAIL: (eventId) =>
      `management/audit/${encodeURIComponent(eventId)}/`,
   MANAGEMENT_MEMBERSHIPS: "management/memberships/",
   MANAGEMENT_MEMBERSHIP_DETAIL: (membershipId) =>
      `management/memberships/${encodeURIComponent(membershipId)}/`,
   MANAGEMENT_INVITATIONS: "management/invitations/",
   MANAGEMENT_INVITATION_DETAIL: (invitationId) =>
      `management/invitations/${encodeURIComponent(invitationId)}/`,

   PUBLIC_REACH_EVENTS: "public-reach/events/",
   // Auth & User
   LOGIN: "auth/login/",
   REGISTER: "auth/register/",
   PROFILE: "auth/profile/",
   PROFILE_UPDATE: "auth/profile/update/",
   MY_CLAIMS: "auth/my-claims/",
   GOOGLE_LOGIN: "auth/google/",
   PASSWORD_RESET: "auth/password-reset/",
   PASSWORD_RESET_CONFIRM: "auth/password-reset/confirm/",
   ONBOARDING_COMPLETE: "auth/onboarding/complete/",
   VERIFY_EMAIL: "auth/verify-email/",
   SEND_VERIFICATION: "auth/send-verification/",
   USER_SEARCH: "users/search/",
   USER_PROFILE: (username) => `users/${encodeURIComponent(username)}/`,
   USER_THREADS: (username) => `users/${encodeURIComponent(username)}/threads/`,
   USER_CONTRIBUTIONS: (username) => `users/${encodeURIComponent(username)}/evidence/`,
   USER_FOLLOW: (username) => `users/${encodeURIComponent(username)}/follow/`,
   USER_FOLLOWERS: (username) => `users/${encodeURIComponent(username)}/followers/`,
   USER_FOLLOWING: (username) => `users/${encodeURIComponent(username)}/following/`,

   // Persistent Notifications
   NOTIFICATIONS: "notifications/",
   NOTIFICATION_UNREAD_COUNT: "notifications/unread-count/",
   NOTIFICATION_MARK_READ: (notificationId) =>
      `notifications/${encodeURIComponent(notificationId)}/read/`,
   NOTIFICATION_MARK_ALL_READ: "notifications/mark-all-read/",
   NOTIFICATION_STREAM: "notifications/stream/",

   // Claims & Threads
   CLAIMS: "claims/",
   THREADS: "threads/",

   // Moderation
   COMMUNITY_REPORTS: "community-reports/",
   COMMUNITY_GUIDELINES: "community/guidelines/",
   COMMUNITY_STANDING: "community/standing/",
   COMMUNITY_MODERATION_OUTCOME: (decisionId) =>
      `community/moderation/outcomes/${encodeURIComponent(decisionId)}/`,
   COMMUNITY_MODERATION_RECONSIDERATION: (decisionId) =>
      `community/moderation/outcomes/${encodeURIComponent(decisionId)}/reconsideration/`,
   COMMUNITY_ACCOUNT_ENFORCEMENT_SEEN: (enforcementId) =>
      `community/account-enforcements/${encodeURIComponent(enforcementId)}/seen/`,
   COMMUNITY_ACCOUNT_ENFORCEMENT_REVIEW: (enforcementId) =>
      `community/account-enforcements/${encodeURIComponent(enforcementId)}/review/`,
   SAFETY_ACCOUNT_ENFORCEMENTS: "moderation/safety/account-enforcements/",
   SAFETY_ACCOUNT_ENFORCEMENT: (caseId) =>
      `moderation/safety/cases/${encodeURIComponent(caseId)}/account-enforcement/`,
   SAFETY_ACCOUNT_ENFORCEMENT_LIFT: (enforcementId) =>
      `moderation/safety/account-enforcements/${encodeURIComponent(enforcementId)}/lift/`,
   SAFETY_ACCOUNT_ENFORCEMENT_REVIEW_START: (reviewId) =>
      `moderation/safety/account-enforcement-reviews/${encodeURIComponent(reviewId)}/start/`,
   SAFETY_ACCOUNT_ENFORCEMENT_REVIEW_RESOLVE: (reviewId) =>
      `moderation/safety/account-enforcement-reviews/${encodeURIComponent(reviewId)}/resolve/`,
   SAFETY_CASES: "moderation/safety/cases/",
   SAFETY_CASE_DETAIL: (caseId) => `moderation/safety/cases/${encodeURIComponent(caseId)}/`,
   SAFETY_CASE_CLAIM: (caseId) => `moderation/safety/cases/${encodeURIComponent(caseId)}/claim/`,
   SAFETY_CASE_RELEASE: (caseId) => `moderation/safety/cases/${encodeURIComponent(caseId)}/release/`,
   SAFETY_CASE_ACTION: (caseId) => `moderation/safety/cases/${encodeURIComponent(caseId)}/action/`,
   SAFETY_RECONSIDERATION_RESOLVE: (caseId) =>
      `moderation/safety/cases/${encodeURIComponent(caseId)}/reconsideration/resolve/`,
   EVIDENCE_CASES: "moderation/evidence/cases/",
   EVIDENCE_CASE_DETAIL: (caseId) => `moderation/evidence/cases/${encodeURIComponent(caseId)}/`,
   EVIDENCE_CASE_ACTION: (caseId) => `moderation/evidence/cases/${encodeURIComponent(caseId)}/action/`,
   ADJUDICATION_CASES: "moderation/adjudication/cases/",
   PUBLICATION_WORK_ITEMS: "moderation/publications/work-items/",
   PUBLICATION_WORK_ITEM_DETAIL: (resourceType, resourceId) =>
      `moderation/publications/work-items/${encodeURIComponent(resourceType)}/${encodeURIComponent(resourceId)}/`,
   FACT_CHECK_DRAFT_CREATE: (claimId) => `moderation/claims/${encodeURIComponent(claimId)}/fact-checks/draft/`,
   FACT_CHECK_DRAFT_UPDATE: (factCheckId) => `moderation/fact-checks/${encodeURIComponent(factCheckId)}/draft/`,
   FACT_CHECK_SUBMIT: (factCheckId) => `moderation/fact-checks/${encodeURIComponent(factCheckId)}/submit/`,
   FACT_CHECK_PUBLISH: (factCheckId) => `moderation/fact-checks/${encodeURIComponent(factCheckId)}/publish/`,
   FACT_CHECK_RETURN_FOR_REWORK: (factCheckId) =>
      `moderation/fact-checks/${encodeURIComponent(factCheckId)}/return-for-rework/`,
   FACT_CHECK_ABANDON: (factCheckId) => `moderation/fact-checks/${encodeURIComponent(factCheckId)}/abandon/`,
   PUBLICATION_LIBRARY: "moderation/publications/library/",
   PUBLICATION_LIBRARY_DETAIL: (publicationId) =>
      `moderation/publications/library/${encodeURIComponent(publicationId)}/`,
   FACTUAL_CORRECTION_COLLECTION: "moderation/publications/factual-corrections/",
   FACTUAL_CORRECTION_DETAIL: (requestId) =>
      `moderation/publications/factual-corrections/${encodeURIComponent(requestId)}/`,
   FACTUAL_CORRECTION_REQUEST: (predecessorId) =>
      `moderation/publications/${encodeURIComponent(predecessorId)}/factual-corrections/request/`,
   FACTUAL_CORRECTION_EVIDENCE_REVIEW: (requestId, evidenceId) =>
      `moderation/publications/factual-corrections/${encodeURIComponent(requestId)}/evidence/${encodeURIComponent(evidenceId)}/review/`,
   FACTUAL_CORRECTION_PROPOSAL: (requestId) =>
      `moderation/publications/factual-corrections/${encodeURIComponent(requestId)}/proposal/`,
   FACTUAL_CORRECTION_PROPOSAL_PREPARE: (requestId) =>
      `moderation/publications/factual-corrections/${encodeURIComponent(requestId)}/proposal/prepare/`,
   FACTUAL_CORRECTION_PUBLISH: (requestId) =>
      `moderation/publications/factual-corrections/${encodeURIComponent(requestId)}/publish/`,
   FACTUAL_CORRECTION_CANCEL: (requestId) =>
      `moderation/publications/factual-corrections/${encodeURIComponent(requestId)}/cancel/`,
   EDITORIAL_REVISION_DRAFT_CREATE: (predecessorId) =>
      `moderation/publications/${encodeURIComponent(predecessorId)}/editorial-revisions/draft/`,
   EDITORIAL_REVISION_DRAFT_UPDATE: (revisionId) =>
      `moderation/publications/editorial-revisions/${encodeURIComponent(revisionId)}/draft/`,
   EDITORIAL_REVISION_SUBMIT: (revisionId) =>
      `moderation/publications/editorial-revisions/${encodeURIComponent(revisionId)}/submit/`,
   EDITORIAL_REVISION_RETURN_FOR_REWORK: (revisionId) =>
      `moderation/publications/editorial-revisions/${encodeURIComponent(revisionId)}/return-for-rework/`,
   EDITORIAL_REVISION_ABANDON: (revisionId) =>
      `moderation/publications/editorial-revisions/${encodeURIComponent(revisionId)}/abandon/`,
   EDITORIAL_REVISION_PUBLISH: (revisionId) =>
      `moderation/publications/editorial-revisions/${encodeURIComponent(revisionId)}/publish/`,

   // Verification Workspace
   VERIFICATION_INTAKE: "verification/intake/",
   VERIFICATION_WORKLOAD: "verification/workload/",
   VERIFICATION_INVESTIGATION_DETAIL: (assignmentId) =>
      `verification/investigations/${encodeURIComponent(assignmentId)}/`,
   ORGANIZATION_VERIFICATION_ANALYTICS: (organizationId) =>
      `organizations/${encodeURIComponent(organizationId)}/analytics/verification/`,
   VERIFICATION_INTELLIGENCE: (claimId) =>
      `verification/claims/${encodeURIComponent(claimId)}/intelligence/`,
   VERIFICATION_ASSIGNMENT_CLAIM: (assignmentId) => `verification/assignments/${assignmentId}/claim/`,
   VERIFICATION_ASSIGNMENT_RELEASE: (assignmentId) => `verification/assignments/${assignmentId}/release/`,
   ORGANIZATION_MEMBERS: (organizationId) => `organizations/${organizationId}/members/`,
   ORGANIZATION_PUBLIC_PROFILE: (organizationId) => `organizations/${organizationId}/public-profile/`,
   ORGANIZATION_PUBLIC_PROFILE_LOGO: (organizationId) => `organizations/${organizationId}/public-profile/logo/`,
   ORGANIZATION_MEMBER_ROLE: (organizationId, membershipId) =>
      `organizations/${organizationId}/members/${membershipId}/role/`,
   ORGANIZATION_MEMBER_SUSPEND: (organizationId, membershipId) =>
      `organizations/${organizationId}/members/${membershipId}/suspend/`,
   ORGANIZATION_MEMBER_RESTORE: (organizationId, membershipId) =>
      `organizations/${organizationId}/members/${membershipId}/restore/`,
   ORGANIZATION_MEMBER_REMOVE: (organizationId, membershipId) =>
      `organizations/${organizationId}/members/${membershipId}/remove/`,
   ORGANIZATION_INVITATION_DETAIL: (token) => `organization-invitations/${encodeURIComponent(token)}/`,
   ORGANIZATION_INVITATION_ACCEPT: (token) => `organization-invitations/${encodeURIComponent(token)}/accept/`,
   ORGANIZATION_INVITATIONS: (organizationId) => `organizations/${organizationId}/invitations/`,
   ORGANIZATION_INVITATION_RESEND: (organizationId, invitationId) =>
      `organizations/${organizationId}/invitations/${invitationId}/resend/`,
   ORGANIZATION_INVITATION_CANCEL: (organizationId, invitationId) =>
      `organizations/${organizationId}/invitations/${invitationId}/cancel/`,
   ACCOUNTABILITY_ORGANIZATION: "accountability/organization/",
   ACCOUNTABILITY_PLATFORM_SAFETY: "accountability/platform-safety/",

   // Public Partner Presence
   PUBLIC_PARTNERS: "partners/",
   PUBLIC_PARTNER_DETAIL: (slug) => `partners/${encodeURIComponent(slug)}/`,
   PUBLIC_PARTNER_FOLLOW: (slug) => `partners/${encodeURIComponent(slug)}/follow/`,
   PUBLIC_PARTNER_FACT_CHECKS: (slug) => `partners/${encodeURIComponent(slug)}/fact-checks/`,
   PUBLIC_PARTNER_FACT_CHECK_DETAIL: (slug, publicationId) =>
      `partners/${encodeURIComponent(slug)}/fact-checks/${encodeURIComponent(publicationId)}/`,

   // Other
   POLLING: "polling/",
};

// ── Community Evidence Assessment Options ──
// Human-selectable claim assessments attached to a submitted evidence item.
// Keep legacy verdict metadata above for historical display, but new submissions
// and edits intentionally exclude UNVERIFIED and OUT_OF_SCOPE.
export const EVIDENCE_ASSESSMENT_OPTIONS = [
   {
      value: "FACT",
      label: "Fact",
      desc: "This evidence supports the claim as stated.",
   },
   {
      value: "FAKE",
      label: "Fake",
      desc: "This evidence contradicts the claim as stated.",
   },
   {
      value: "MISLEADING",
      label: "Misleading",
      desc: "This evidence suggests the claim is partly accurate but missing or distorting important context.",
   },
   {
      value: "SATIRE",
      label: "Satire",
      desc: "This evidence indicates the content is satire or parody rather than factual reporting.",
   },
];

// ── Community Investigation Focus Options ──
// Author-selected context describing what contributors should examine.
// These values do not change verdicts, confidence, priority, or authority.
export const ESCALATION_OPTIONS = [
   {
      value: "INCORRECT_VERDICT",
      label: "Question the AI assessment",
      desc: "You think the AI verdict may be incorrect or deserves further examination.",
      icon: "alert-circle",
   },
   {
      value: "LOW_CONFIDENCE",
      label: "Low AI confidence",
      desc: "The AI assessment is uncertain and more evidence may help.",
      icon: "bar-chart",
   },
   {
      value: "UNVERIFIED_RESULT",
      label: "Needs further verification",
      desc: "The claim remains unverified and would benefit from additional evidence or review.",
      icon: "search",
   },
   {
      value: "MISSING_CONTEXT",
      label: "Missing context",
      desc: "Important context may be absent from the claim or analysis.",
      icon: "help-circle",
   },
   {
      value: "OUTDATED_INFO",
      label: "Possibly outdated information",
      desc: "The claim or supporting information may have changed over time.",
      icon: "clock",
   },
   {
      value: "OTHER",
      label: "Other concern",
      desc: "There is another reason this claim would benefit from community review.",
      icon: "more-horizontal",
   },
];

// ── Verdict Colors Mapping ──
// Simple color lookup for verdict values (used in results, badges, etc.)
export const VERDICT_COLORS = {
   FACT: VERDICT_CONFIG.FACT.color,
   FAKE: VERDICT_CONFIG.FAKE.color,
   MISLEADING: VERDICT_CONFIG.MISLEADING.color,
   SATIRE: VERDICT_CONFIG.SATIRE.color,
   UNVERIFIED: VERDICT_CONFIG.UNVERIFIED.color,
   OUT_OF_SCOPE: VERDICT_CONFIG.OUT_OF_SCOPE.color,
   PENDING: VERDICT_CONFIG.PENDING.color,
};

// ── Verdict Metadata (Lowercase) ──
// Maps lowercase verdict names to their configuration (for case-insensitive lookups)
export const VERDICT_META = {
   fact: VERDICT_CONFIG.FACT,
   fake: VERDICT_CONFIG.FAKE,
   misleading: VERDICT_CONFIG.MISLEADING,
   satire: VERDICT_CONFIG.SATIRE,
   unverified: VERDICT_CONFIG.UNVERIFIED,
   out_of_scope: VERDICT_CONFIG.OUT_OF_SCOPE,
   pending: VERDICT_CONFIG.PENDING,
};

// ── Evidence Verdict Metadata ──
// Maps evidence submission types to their visual properties and icons
// Used in ThreadDetailPage for evidence type selection
export const EVIDENCE_VERDICT_META = {
   FACT: {
      color: "var(--verdict-fact-text)",
      bg: "var(--verdict-fact-bg)",
      border: "var(--verdict-fact-border)",
      icon: "check-circle",
      label: "Fact",
   },
   FAKE: {
      color: "var(--verdict-fake-text)",
      bg: "var(--verdict-fake-bg)",
      border: "var(--verdict-fake-border)",
      icon: "x-circle",
      label: "Fake",
   },
   MISLEADING: {
      color: "var(--verdict-misleading-text)",
      bg: "var(--verdict-misleading-bg)",
      border: "var(--verdict-misleading-border)",
      icon: "alert-triangle",
      label: "Misleading",
   },
   SATIRE: {
      color: "var(--verdict-satire-text)",
      bg: "var(--verdict-satire-bg)",
      border: "var(--verdict-satire-border)",
      icon: "wand",
      label: "Satire",
   },
   UNVERIFIED: {
      color: "var(--verdict-unverified-text)",
      bg: "var(--verdict-unverified-bg)",
      border: "var(--verdict-unverified-border)",
      icon: "help-circle",
      label: "Unverified",
   },
   OUT_OF_SCOPE: {
      color: "var(--verdict-outofscope-text)",
      bg: "var(--verdict-outofscope-bg)",
      border: "var(--verdict-outofscope-border)",
      icon: "x-octagon",
      label: "Out of Scope",
   },
};
