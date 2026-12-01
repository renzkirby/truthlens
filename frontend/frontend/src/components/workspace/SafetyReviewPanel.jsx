import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { useAuth } from "../../hooks/useAuth";
import { useNotification } from "../../hooks/useNotification";
import { resolveApiEndpoint, buildApiUrl } from "../../utils/api";
import { isPartnerSafetyTarget, partnerSafetyReversalLabel } from "../../utils/safetyReviewNavigation.js";
import { userFacingErrorMessage } from "../../utils/userFacingError";
import { showWorkspaceSuccess, WORKSPACE_LONG_TOAST_DURATION } from "../../utils/workspaceToast";
import Icons from "../Icons.jsx";
import Button from "../ui/Button.jsx";
import Select from "../ui/Select.jsx";
import Textarea from "../ui/Textarea.jsx";
import CommunityAccountEnforcementPanel, {
   SafetyAccountActionForm,
} from "./CommunityAccountEnforcementPanel.jsx";

import {
   CONTENT_TYPES, safetyContentLabel, safetyContentIcon, safetyCaseStatusLabel,
   safetyRoute, safetyViewParams, safetyCaseParams,
} from "../../utils/safetyReviewNavigation.js";

import "./SafetyReviewPanel.css";

const ACTIVE_CASE_STATUSES = new Set(["OPEN", "IN_REVIEW", "ESCALATED", "REOPENED"]);

const STATUS_OPTIONS = ["", "OPEN", "IN_REVIEW", "ESCALATED", "REOPENED"];
const ASSIGNMENT_OPTIONS = [
   { value: "", label: "Everyone" },
   { value: "me", label: "Assigned to me" },
   { value: "unassigned", label: "Unassigned" },
];

const ACTION_DETAILS = {
   DISMISS: {
      label: "Dismiss case",
      confirmation: "No policy violation found",
      consequence: "The case will be resolved, its reports closed, and the content will remain visible.",
      notesRequired: false,
   },
   REMOVE: {
      label: "Remove content",
      confirmation: "Confirm policy violation",
      consequence: "The case will be resolved and the reported content will no longer be visible in the Community.",
      notesRequired: true,
   },
   UPHOLD_RECONSIDERATION: {
      label: "Keep content removed",
      confirmation: "Keep the original removal",
      consequence: "The content will stay removed and the removal review will be closed.",
      notesRequired: true,
   },
   REVERSE_RECONSIDERATION: {
      label: "Reverse removal",
      confirmation: "Reverse the original removal",
      consequence: "The original removal will be reversed and affected Trust Scores recalculated. Content is only visible if all other visibility requirements are met.",
      notesRequired: true,
   },
};

function SafetyContentType({ type, className = "safety-content-type", suffix = "" }) {
   const iconName = safetyContentIcon(type);
   return (
      <span className={className}>
         {iconName && (
            <span className="safety-content-type-icon" aria-hidden="true">
               <Icons name={iconName} size={15} />
            </span>
         )}
         <span>{safetyContentLabel(type)}{suffix}</span>
      </span>
   );
}

function formatLabel(value, fallback = "Unknown") {
   if (!value) {
      return fallback;
   }

   return String(value)
      .replaceAll("_", " ")
      .toLowerCase()
      .replace(/\b\w/g, (character) => character.toUpperCase());
}

const SENSITIVE_REPORT_REASONS = new Set([
   "VIOLENCE_DANGEROUS",
   "SEXUAL_EXPLOITATIVE",
]);

function isSensitiveReportReason(reason) {
   return SENSITIVE_REPORT_REASONS.has(String(reason || "").toUpperCase());
}

function formatDateTime(value) {
   if (!value) {
      return "Unknown";
   }

   const date = new Date(value);

   if (Number.isNaN(date.getTime())) {
      return "Unknown";
   }

   return new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
   }).format(date);
}

function getCaseTitle(caseItem) {
   if (caseItem?.target?.type && caseItem.target.type !== "THREAD") {
      return caseItem.target.excerpt || (formatLabel(caseItem.target.type) + " content");
   }
   return (
      caseItem?.target?.excerpt ||
      caseItem?.thread?.caption ||
      caseItem?.thread?.claim?.context_text ||
      "Related discussion unavailable"
   );
}

function getTargetOwnerLabel(caseItem) {
   if (caseItem?.target?.type === "PARTNER_POST") return caseItem.target.organization?.name || "Partner organization";
   const username = caseItem?.target?.owner?.username;
   return username ? ("@" + username) : "Unknown owner";
}

function PartnerReviewContext({ detail }) {
   const { authFetch } = useAuth();
   const [image, setImage] = useState(null);
   const [imageError, setImageError] = useState(null);
   const [showImage, setShowImage] = useState(false);
   const content = detail.partner_content;
   const hasImage = Boolean(content?.image_available);

   useEffect(() => {
      if (!showImage || !hasImage) return undefined;
      let active = true;
      let objectUrl;

      authFetch(buildApiUrl(`safety/partner-publication-image/${detail.id}/`), { responseType: "blob" })
         .then(blob => {
            if (!active) return;
            if (!(blob instanceof Blob) || blob.type !== "image/png") throw new Error("Invalid image");
            objectUrl = URL.createObjectURL(blob);
            setImage({ caseId: detail.id, url: objectUrl });
         })
         .catch(() => {
            if (active) {
               setImageError({
                  caseId: detail.id,
                  message: "The image could not be loaded.",
               });
            }
         });

      return () => {
         active = false;
         if (objectUrl) URL.revokeObjectURL(objectUrl);
      };
   }, [authFetch, detail.id, showImage, hasImage]);

   if (!content) return null;

   const currentImage = image?.caseId === detail.id ? image.url : null;
   const currentImageError = imageError?.caseId === detail.id ? imageError.message : "";

   return <div className="safety-partner-context">
      <p><strong>{detail.target?.organization?.name || "Partner organization"}</strong> · {detail.target?.content_type === "ARTICLE" ? "Article" : "Post"}</p>
      {content.title && <h5>{content.title}</h5>}
      <p className="safety-partner-body">{content.body || "Publication content unavailable."}</p>
      {content.withdrawn && <p>Publication withdrawn by the organization.</p>}
      {content.safety_removed && <p>Publication removed by Platform Safety.</p>}
      {content.comment && <div className="safety-partner-comment"><strong>Reported personal comment</strong><p className="safety-partner-body">{content.comment.body}</p>{content.comment.withdrawn && <p>Comment withdrawn.</p>}{content.comment.safety_removed && <p>Comment removed by Platform Safety.</p>}</div>}
      <small>Current review context, not a historical decision snapshot.</small>
      {hasImage && <div>
         <Button variant="secondary" onClick={() => {
            if (!showImage) {
               setImage(null);
               setImageError(null);
            }
            setShowImage(value => !value);
         }}>{showImage ? "Hide image" : "View reported publication image"}</Button>
         {showImage && !currentImage && !currentImageError && <p role="status">Loading image…</p>}
         {showImage && currentImageError && <p role="alert">{currentImageError}</p>}
         {showImage && currentImage && <img className="safety-partner-image" src={currentImage} alt={content.image_alt || "Reported publication image"} />}
      </div>}
   </div>;
}

function getAssignmentLabel(caseItem, currentUserId) {
   const assignedTo = caseItem?.assigned_to;

   if (!assignedTo) {
      return "Unassigned";
   }

   if (String(assignedTo.id) === String(currentUserId)) {
      return "Assigned to you";
   }

   return assignedTo.username ? `Assigned to @${assignedTo.username}` : "Assigned to another reviewer";
}

function requiresServerReconciliation(error) {
   return error?.status === 404 || error?.status === 409;
}

function formatCaseReference(caseId) {
   return String(caseId || "").slice(0, 8);
}

function SafetyReviewPanel() {
   const { authFetch, user, refreshUser } = useAuth();
   const { addToast } = useNotification();
   const navigate = useNavigate();
   const [searchParams, setSearchParams] = useSearchParams();
   const initialCaseIdRef = useRef(safetyRoute(searchParams).caseId);
   const [view, setView] = useState(() => safetyRoute(searchParams).view);
   const acceptedSearchRef = useRef(searchParams.toString());
   const [accountDraft, setAccountDraft] = useState(false);
   const [accountBusy, setAccountBusy] = useState(false);
   const [accessRevoked, setAccessRevoked] = useState(false);

   const [filters, setFilters] = useState({
      status: "",
      assigned: "",
      target_type: "",
   });
   const [queue, setQueue] = useState({ count: 0, results: [] });
   const [queueLoading, setQueueLoading] = useState(true);
   const [queueError, setQueueError] = useState("");
   const [queueRequestVersion, setQueueRequestVersion] = useState(0);

   const [selectedCaseId, setSelectedCaseId] = useState(initialCaseIdRef.current || null);
   const [detail, setDetail] = useState(null);
   const [detailLoading, setDetailLoading] = useState(Boolean(initialCaseIdRef.current));
   const [detailError, setDetailError] = useState("");
   const [detailUnavailable, setDetailUnavailable] = useState(false);
   const [detailRequestVersion, setDetailRequestVersion] = useState(0);

   const [notice, setNotice] = useState("");
   const [actionError, setActionError] = useState("");
   const [pendingOperation, setPendingOperation] = useState(null);
   const [confirmingRelease, setConfirmingRelease] = useState(false);
   const [decisionAction, setDecisionAction] = useState(null);
   const [decisionNotes, setDecisionNotes] = useState("");
   const [decisionViolationCode, setDecisionViolationCode] = useState("");
   const [confirmedReportIds, setConfirmedReportIds] = useState([]);
   const [showAccountActionForm, setShowAccountActionForm] = useState(false);

   const queueRequestIdRef = useRef(0);
   const detailRequestIdRef = useRef(0);
   const safetyGenerationRef = useRef(0);
   const accessRevokedRef = useRef(false);
   const mountedRef = useRef(true);
   const selectedCaseIdRef = useRef(initialCaseIdRef.current || null);
   const queueHeadingRef = useRef(null);
   const detailRegionRef = useRef(null);
   const detailHeadingRef = useRef(null);
   const focusDetailAfterLoadRef = useRef(false);
   const focusDetailAfterMutationRef = useRef(false);
   const focusDetailErrorRef = useRef(false);
   const detailErrorRef = useRef(null);
   const decisionNotesRef = useRef(null);
   const dismissActionRef = useRef(null);
   const removeActionRef = useRef(null);
   const upholdReconsiderationRef = useRef(null);
   const reverseReconsiderationRef = useRef(null);
   const decisionReturnFocusRef = useRef(null);
   const releaseTriggerRef = useRef(null);
   const releaseCancelRef = useRef(null);
   const restoreReleaseFocusRef = useRef(false);

   useEffect(() => {
      mountedRef.current = true;
      return () => {
         mountedRef.current = false;
         safetyGenerationRef.current += 1;
         queueRequestIdRef.current += 1;
         detailRequestIdRef.current += 1;
      };
   }, []);

   const revokeSafetyAccess = useCallback((error) => {
      if (!mountedRef.current || accessRevokedRef.current) {
         return;
      }
      accessRevokedRef.current = true;
      safetyGenerationRef.current += 1;
      queueRequestIdRef.current += 1;
      detailRequestIdRef.current += 1;
      selectedCaseIdRef.current = null;
      focusDetailAfterLoadRef.current = false;
      focusDetailAfterMutationRef.current = false;
      focusDetailErrorRef.current = false;
      decisionReturnFocusRef.current = null;
      restoreReleaseFocusRef.current = false;
      setAccessRevoked(true);
      setAccountDraft(false);
      setAccountBusy(false);
      setQueue({ count: 0, results: [] });
      setQueueLoading(false);
      setQueueError("");
      setSelectedCaseId(null);
      setDetail(null);
      setDetailLoading(false);
      setDetailError("");
      setDetailUnavailable(false);
      setPendingOperation(null);
      setConfirmingRelease(false);
      setDecisionAction(null);
      setDecisionNotes("");
      setShowAccountActionForm(false);
      setNotice("");
      setActionError("");
      if (error?.status === 403) {
         refreshUser().catch(() => null);
      }
   }, [refreshUser]);

   const safetyFetch = useCallback(async (url, options) => {
      if (accessRevokedRef.current || !mountedRef.current) {
         throw new Error("Platform Safety access is no longer available.");
      }
      const generation = safetyGenerationRef.current;
      try {
         // Allow normal auth refresh first; only a final 401 or direct 403 revokes Safety access.
         return await authFetch(url, options);
      } catch (error) {
         if (generation === safetyGenerationRef.current && (error?.status === 401 || error?.status === 403)) {
            revokeSafetyAccess(error);
         }
         throw error;
      }
   }, [authFetch, revokeSafetyAccess]);

   const queueUrl = useMemo(() => {
      const query = new URLSearchParams();

      if (filters.status) {
         query.set("status", filters.status);
      }

      if (filters.assigned) {
         query.set("assigned", filters.assigned);
      }
      if (filters.target_type) {
         query.set("target_type", filters.target_type);
      }

      const queryString = query.toString();
      const endpoint = resolveApiEndpoint("SAFETY_CASES");

      return queryString ? `${endpoint}?${queryString}` : endpoint;
   }, [filters]);

   useEffect(() => {
      if (view !== "content" || accessRevokedRef.current) {
         return undefined;
      }
      let cancelled = false;
      const requestId = queueRequestIdRef.current + 1;
      queueRequestIdRef.current = requestId;

      safetyFetch(queueUrl, { method: "GET" })
         .then((data) => {
            if (cancelled || queueRequestIdRef.current !== requestId) {
               return;
            }

            setQueue({
               count: Number(data?.count ?? 0),
               results: Array.isArray(data?.results) ? data.results : [],
            });
            setQueueError("");
         })
         .catch((error) => {
            if (cancelled || queueRequestIdRef.current !== requestId) {
               return;
            }

            setQueueError(userFacingErrorMessage(error, {
               fallback: "We couldn't load the Platform Safety queue. Try again.",
               authMessage: "Your session has expired. Sign in again to load Platform Safety.",
               permissionMessage: "Your account doesn't have permission to review Platform Safety cases.",
               serviceMessage: "Platform Safety is temporarily unavailable. Try again shortly.",
            }));
         })
         .finally(() => {
            if (!cancelled && queueRequestIdRef.current === requestId) {
               setQueueLoading(false);
            }
         });

      return () => {
         cancelled = true;
      };
   }, [safetyFetch, queueRequestVersion, queueUrl, view]);

   useEffect(() => {
      if (view !== "content" || !selectedCaseId || accessRevokedRef.current) {
         return undefined;
      }

      let cancelled = false;
      const requestId = detailRequestIdRef.current + 1;
      detailRequestIdRef.current = requestId;

      safetyFetch(resolveApiEndpoint("SAFETY_CASE_DETAIL", selectedCaseId), {
         method: "GET",
      })
         .then((data) => {
            if (cancelled || detailRequestIdRef.current !== requestId) {
               return;
            }

            setDetail(data);
            setDetailError("");
            setDetailUnavailable(false);
         })
         .catch((error) => {
            if (cancelled || detailRequestIdRef.current !== requestId) {
               return;
            }

            const isUnavailable = error?.status === 404;

            setDetail(null);
            focusDetailAfterLoadRef.current = false;
            focusDetailAfterMutationRef.current = false;
            focusDetailErrorRef.current = true;
            setDetailError(
               isUnavailable
                  ? "This Safety case is no longer available. The queue has been refreshed."
                  : userFacingErrorMessage(error, {
                       fallback: "We couldn't load this Safety case. Try again.",
                       authMessage: "Your session has expired. Sign in again to load this Safety case.",
                       permissionMessage: "Your account doesn't have permission to review this Safety case.",
                       serviceMessage: "This Safety case is temporarily unavailable. Try again shortly.",
                    }),
            );
            setDetailUnavailable(isUnavailable);

            if (isUnavailable) {
               // Keep the linked case selected so its unavailable message remains visible.
               setActionError("");
               setQueueLoading(true);
               setQueueRequestVersion((current) => current + 1);
            }
         })
         .finally(() => {
            if (!cancelled && detailRequestIdRef.current === requestId) {
               setDetailLoading(false);
            }
         });

      return () => {
         cancelled = true;
      };
   }, [safetyFetch, detailRequestVersion, selectedCaseId, view]);

   useEffect(() => {
      if (!detail) {
         return;
      }

      if (focusDetailAfterMutationRef.current) {
         focusDetailAfterMutationRef.current = false;
         focusDetailAfterLoadRef.current = false;
         detailHeadingRef.current?.focus();
         return;
      }

      if (!focusDetailAfterLoadRef.current) {
         return;
      }

      focusDetailAfterLoadRef.current = false;

      if (window.matchMedia("(max-width: 760px)").matches) {
         detailHeadingRef.current?.focus();
      }
   }, [detail]);

   useEffect(() => {
      if (decisionAction) {
         decisionNotesRef.current?.focus();
         return;
      }

      const returnAction = decisionReturnFocusRef.current;

      if (!returnAction) {
         return;
      }

      decisionReturnFocusRef.current = null;

      if (returnAction === "DISMISS") {
         dismissActionRef.current?.focus();
      } else if (returnAction === "REMOVE") {
         removeActionRef.current?.focus();
      } else if (returnAction === "UPHOLD_RECONSIDERATION") {
         upholdReconsiderationRef.current?.focus();
      } else if (returnAction === "REVERSE_RECONSIDERATION") {
         reverseReconsiderationRef.current?.focus();
      }
   }, [decisionAction]);

   useEffect(() => {
      if (confirmingRelease) {
         releaseCancelRef.current?.focus();
         return;
      }

      if (restoreReleaseFocusRef.current) {
         restoreReleaseFocusRef.current = false;
         releaseTriggerRef.current?.focus();
      }
   }, [confirmingRelease]);

   useEffect(() => {
      if (detailError && focusDetailErrorRef.current) {
         focusDetailErrorRef.current = false;
         detailErrorRef.current?.focus();
      }
   }, [detailError]);

   const requestQueueRefresh = ({ clearMessages = false } = {}) => {
      if (accessRevokedRef.current) {
         return;
      }
      setQueueLoading(true);
      setQueueError("");

      if (clearMessages) {
         setNotice("");
         setActionError("");
      }

      setQueueRequestVersion((current) => current + 1);
   };

   const requestDetailRefresh = (caseId) => {
      if (accessRevokedRef.current || !caseId || selectedCaseIdRef.current !== caseId) {
         return;
      }

      setDetail(null);
      setDetailLoading(true);
      setDetailError("");
      setDetailUnavailable(false);
      setDetailRequestVersion((current) => current + 1);
   };

   const handleQueueRetry = () => {
      requestQueueRefresh();
      queueHeadingRef.current?.focus();
   };

   const handleDetailRetry = () => {
      requestDetailRefresh(selectedCaseId);
      detailRegionRef.current?.focus();
   };

   const resetSelection = useCallback((caseId = null) => {
      detailRequestIdRef.current += 1;
      selectedCaseIdRef.current = caseId;
      focusDetailAfterLoadRef.current = Boolean(caseId);
      focusDetailAfterMutationRef.current = false;
      focusDetailErrorRef.current = false;
      decisionReturnFocusRef.current = null;
      restoreReleaseFocusRef.current = false;
      setSelectedCaseId(caseId);
      setDetail(null);
      setDetailLoading(Boolean(caseId));
      setDetailError("");
      setDetailUnavailable(false);
      setActionError("");
      setConfirmingRelease(false);
      setDecisionAction(null);
      setDecisionNotes("");
      setDecisionViolationCode("");
      setConfirmedReportIds([]);
      setShowAccountActionForm(false);
      setAccountDraft(false);
   }, []);

   const hasUnfinishedReview = Boolean((decisionAction && (decisionNotes.trim() || decisionViolationCode || confirmedReportIds.length)) || accountDraft);
   const navigationBusy = Boolean(pendingOperation || accountBusy);
   const canLeaveReview = useCallback(() => {
      if (navigationBusy) return false;
      return !hasUnfinishedReview || window.confirm("Leave this review? Your unfinished review will not be saved.");
   }, [hasUnfinishedReview, navigationBusy]);

   useEffect(() => {
      if (!hasUnfinishedReview && !navigationBusy) return undefined;
      const preventUnload = (event) => {
         event.preventDefault();
         event.returnValue = "";
      };
      window.addEventListener("beforeunload", preventUnload);
      return () => window.removeEventListener("beforeunload", preventUnload);
   }, [hasUnfinishedReview, navigationBusy]);

   const applySafetyLocation = useCallback((params) => {
      const next = safetyRoute(params);
      acceptedSearchRef.current = params.toString();
      if (next.view !== view || next.caseId !== selectedCaseIdRef.current) {
         resetSelection(next.caseId);
         setAccountDraft(false);
         setNotice("");
      }
      if (next.view !== view) {
         queueRequestIdRef.current += 1;
         setQueueLoading(true);
         setQueueError("");
         setView(next.view);
      }
   }, [resetSelection, view]);

   // Keep existing case deep links and browser Back/Forward synchronized.
   useEffect(() => {
      if (searchParams.toString() === acceptedSearchRef.current) return;
      if (!canLeaveReview()) {
         setSearchParams(new URLSearchParams(acceptedSearchRef.current), { replace: true });
         return;
      }
      applySafetyLocation(searchParams);
   }, [searchParams, setSearchParams, canLeaveReview, applySafetyLocation]);

   const goToSafetyLocation = (params, { replace = false } = {}) => {
      if (!canLeaveReview()) return false;
      applySafetyLocation(params);
      setSearchParams(params, { replace });
      return true;
   };

   const handleReturnToQueue = () => {
      if (goToSafetyLocation(safetyCaseParams(searchParams, null), { replace: true })) {
         window.requestAnimationFrame(() => queueHeadingRef.current?.focus());
      }
   };

   const reconcileConflict = (caseId, error) => {
      setNotice("");
      requestQueueRefresh();

      const conflictMessage = userFacingErrorMessage(error, {
         conflictMessage: "This Safety case changed before the request completed. Refresh it and review the latest status.",
      });

      if (selectedCaseIdRef.current === caseId) {
         setActionError(conflictMessage);
         setConfirmingRelease(false);
         decisionReturnFocusRef.current = null;
         restoreReleaseFocusRef.current = false;
         focusDetailAfterMutationRef.current = true;
         setDecisionAction(null);
         requestDetailRefresh(caseId);
      } else {
         setNotice(`Case ${formatCaseReference(caseId)}: ${conflictMessage}`);
      }
   };

   const reportMutationFailure = (caseId, message) => {
      if (selectedCaseIdRef.current === caseId) {
         setActionError(message);
      } else {
         setNotice(`Case ${formatCaseReference(caseId)}: ${message}`);
      }
   };

   const updateQueueCase = (updatedCase) => {
      setQueue((current) => ({
         ...current,
         results: current.results.map((caseItem) =>
            caseItem.id === updatedCase.id ? { ...caseItem, ...updatedCase } : caseItem,
         ),
      }));
   };

   const removeCompletedQueueCase = (caseId) => {
      setQueue((current) => {
         const remainsInQueue = current.results.some((caseItem) => caseItem.id === caseId);

         return {
            count: remainsInQueue ? Math.max(0, current.count - 1) : current.count,
            results: current.results.filter((caseItem) => caseItem.id !== caseId),
         };
      });
   };

   const handleFilterChange = (filterName, value) => {
      if (!canLeaveReview()) return;
      const params = safetyCaseParams(searchParams, null);
      acceptedSearchRef.current = params.toString();
      resetSelection();
      queueRequestIdRef.current += 1;
      setFilters((current) => ({ ...current, [filterName]: value }));
      setQueue({ count: 0, results: [] });
      setQueueLoading(true);
      setQueueError("");
      setNotice("");
      setSearchParams(params, { replace: true });
   };

   const handleClearFilters = () => {
      if (!canLeaveReview()) return;
      const params = safetyCaseParams(searchParams, null);
      acceptedSearchRef.current = params.toString();
      resetSelection();
      queueRequestIdRef.current += 1;
      setFilters({ status: "", assigned: "", target_type: "" });
      setQueue({ count: 0, results: [] });
      setQueueLoading(true);
      setQueueError("");
      setNotice("");
      setSearchParams(params, { replace: true });
   };

   const handleSelectCase = (caseId) => {
      if (String(selectedCaseIdRef.current) === String(caseId)) return;
      goToSafetyLocation(safetyCaseParams(searchParams, caseId));
   };

   const handleOpenReleaseConfirmation = () => {
      restoreReleaseFocusRef.current = false;
      setConfirmingRelease(true);
   };

   const handleCancelReleaseConfirmation = () => {
      restoreReleaseFocusRef.current = true;
      setConfirmingRelease(false);
   };

   const handleOpenDecision = (action) => {
      decisionReturnFocusRef.current = action;
      setActionError("");
      setDecisionAction(action);
      setDecisionNotes("");
      setDecisionViolationCode("");
      setConfirmedReportIds([]);
   };

   const handleCancelDecision = () => {
      setDecisionAction(null);
      setDecisionNotes("");
      setDecisionViolationCode("");
      setConfirmedReportIds([]);
      setActionError("");
   };

   const toggleConfirmedReport = (reportId) => {
      const normalizedId = String(reportId);
      setConfirmedReportIds((current) => (
         current.includes(normalizedId)
            ? current.filter((id) => id !== normalizedId)
            : [...current, normalizedId]
      ));
      setActionError("");
   };

   const handleClaim = async () => {
      if (accessRevokedRef.current || !detail?.id || pendingOperation) {
         return;
      }

      const caseId = detail.id;
      const generation = safetyGenerationRef.current;
      setPendingOperation({ caseId, kind: "claim" });
      setActionError("");
      setNotice("");

      try {
         const updatedCase = await safetyFetch(resolveApiEndpoint("SAFETY_CASE_CLAIM", caseId), {
            method: "POST",
         });

         if (generation !== safetyGenerationRef.current) {
            return;
         }

         updateQueueCase(updatedCase);

         if (selectedCaseIdRef.current === caseId) {
            focusDetailAfterMutationRef.current = true;
            setDetail(updatedCase);
         }

         showWorkspaceSuccess(addToast, {
            title: "Case assigned to you",
            message: `Case ${formatCaseReference(caseId)} is now assigned to you.`,
         });
         requestQueueRefresh();
      } catch (error) {
         if (generation !== safetyGenerationRef.current) {
            return;
         }
         if (requiresServerReconciliation(error)) {
            reconcileConflict(caseId, error);
         } else {
            reportMutationFailure(caseId, userFacingErrorMessage(error, {
               fallback: "We couldn't assign this case to you. Refresh the queue and review its current status.",
               authMessage: "Your session has expired. Sign in again before assigning a case.",
               permissionMessage: "Your account doesn't have permission to assign this case.",
               conflictMessage: "This Safety case is no longer available for assignment. Refresh the queue and review its current status.",
               serviceMessage: "Platform Safety actions are temporarily unavailable. Try again shortly.",
            }));
         }
      } finally {
         if (generation === safetyGenerationRef.current) {
            setPendingOperation(null);
         }
      }
   };

   const handleRelease = async () => {
      if (accessRevokedRef.current || !detail?.id || pendingOperation) {
         return;
      }

      const caseId = detail.id;
      const generation = safetyGenerationRef.current;
      setPendingOperation({ caseId, kind: "release" });
      setActionError("");
      setNotice("");

      try {
         const updatedCase = await safetyFetch(resolveApiEndpoint("SAFETY_CASE_RELEASE", caseId), {
            method: "POST",
         });

         if (generation !== safetyGenerationRef.current) {
            return;
         }

         updateQueueCase(updatedCase);

         if (selectedCaseIdRef.current === caseId) {
            focusDetailAfterMutationRef.current = true;
            setDetail(updatedCase);
         }

         restoreReleaseFocusRef.current = false;
         setConfirmingRelease(false);
         showWorkspaceSuccess(addToast, {
            title: "Case unassigned",
            message: `Case ${formatCaseReference(caseId)} is available for another reviewer to take.`,
         });
         requestQueueRefresh();
      } catch (error) {
         if (generation !== safetyGenerationRef.current) {
            return;
         }
         if (requiresServerReconciliation(error)) {
            reconcileConflict(caseId, error);
         } else {
            reportMutationFailure(caseId, userFacingErrorMessage(error, {
               fallback: "We couldn't unassign this case. Refresh the queue and try again.",
               authMessage: "Your session has expired. Sign in again before unassigning a case.",
               permissionMessage: "Your account doesn't have permission to unassign this case.",
               conflictMessage: "This Safety case changed before it could be unassigned. Refresh the queue and review its current status.",
               serviceMessage: "Platform Safety actions are temporarily unavailable. Try again shortly.",
            }));
         }
      } finally {
         if (generation === safetyGenerationRef.current) {
            setPendingOperation(null);
         }
      }
   };

   const handleDecisionSubmit = async (event) => {
      event.preventDefault();

      const action = decisionAction;
      const actionDetail = action ? ACTION_DETAILS[action] : null;
      const notes = decisionNotes.trim();
      const isReconsiderationAction =
         action === "UPHOLD_RECONSIDERATION" || action === "REVERSE_RECONSIDERATION";

      if (accessRevokedRef.current || !detail?.id || !actionDetail || pendingOperation) {
         return;
      }

      if (actionDetail.notesRequired && !notes) {
         setActionError(
            isReconsiderationAction
               ? "Explain why you made this decision."
               : "Review notes are required for this Safety action.",
         );
         return;
      }

      if (action === "REMOVE" && !decisionViolationCode) {
         setActionError("Select the Community Guidelines violation that supports this removal.");
         return;
      }

      const caseId = detail.id;
      const generation = safetyGenerationRef.current;
      setPendingOperation({ caseId, kind: "action", action });
      setActionError("");
      setNotice("");

      try {
         const requestBody = isReconsiderationAction
            ? {
                 outcome: action === "REVERSE_RECONSIDERATION" ? "REVERSED" : "UPHELD",
                 resolution_rationale: notes,
              }
            : {
                 action,
                 notes,
              };

         if (action === "REMOVE") {
            requestBody.violation_code = decisionViolationCode;
            requestBody.confirmed_report_ids = confirmedReportIds;
         }

         const endpoint = isReconsiderationAction
            ? resolveApiEndpoint("SAFETY_RECONSIDERATION_RESOLVE", caseId)
            : resolveApiEndpoint("SAFETY_CASE_ACTION", caseId);

         const updatedCase = await safetyFetch(endpoint, {
            method: "POST",
            body: requestBody,
         });

         if (generation !== safetyGenerationRef.current) {
            return;
         }

         if (selectedCaseIdRef.current === caseId) {
            focusDetailAfterMutationRef.current = true;
            setDetail(updatedCase);
         }

         decisionReturnFocusRef.current = null;
         restoreReleaseFocusRef.current = false;
         setDecisionAction(null);
         setDecisionNotes("");
         setDecisionViolationCode("");
         setConfirmedReportIds([]);
         setConfirmingRelease(false);
         setShowAccountActionForm(false);

         removeCompletedQueueCase(caseId);

         const title =
            action === "REVERSE_RECONSIDERATION"
               ? partnerSafetyReversalLabel(detail?.safety_target_type)
               : action === "UPHOLD_RECONSIDERATION"
                 ? "Content remains removed"
                 : action === "REMOVE"
                   ? "Content removed"
                   : "Safety case dismissed";

         const message =
            action === "REVERSE_RECONSIDERATION"
               ? isPartnerSafetyTarget(detail?.safety_target_type)
                 ? `Case ${formatCaseReference(caseId)} is complete. The removal was reversed; other visibility restrictions may still apply.`
                 : `Case ${formatCaseReference(caseId)} is complete and the content was restored.`
               : action === "UPHOLD_RECONSIDERATION"
                 ? `Case ${formatCaseReference(caseId)} is complete and the original removal remains in place.`
                 : action === "REMOVE"
                   ? `Case ${formatCaseReference(caseId)} is complete and the reported content was removed from the Community.`
                   : `Case ${formatCaseReference(caseId)} is complete. No policy violation was found in this review.`;

         showWorkspaceSuccess(addToast, {
            title,
            message,
            duration: WORKSPACE_LONG_TOAST_DURATION,
         });

         requestQueueRefresh();
      } catch (error) {
         if (generation !== safetyGenerationRef.current) {
            return;
         }
         if (requiresServerReconciliation(error)) {
            reconcileConflict(caseId, error);
         } else {
            reportMutationFailure(caseId, userFacingErrorMessage(error, {
               fallback: isReconsiderationAction
                  ? "We couldn't complete this content removal review. Refresh the case and try again."
                  : "We couldn't complete this Safety action. Refresh the case and try again.",
               authMessage: "Your session has expired. Sign in again before completing this review.",
               permissionMessage: "Your account doesn't have permission to complete this Safety review.",
               conflictMessage: "This Safety case changed before your action completed. Refresh it and review the latest status.",
               serviceMessage: "Platform Safety actions are temporarily unavailable. Try again shortly.",
            }));
         }
      } finally {
         if (generation === safetyGenerationRef.current) {
            setPendingOperation(null);
         }
      }
   };

   const currentUserId = user?.id;
   const isActiveCase = ACTIVE_CASE_STATUSES.has(detail?.status);
   const isAssignedToCurrentUser =
      Boolean(detail?.assigned_to?.id) && String(detail.assigned_to.id) === String(currentUserId);
   const isAssignedToAnother = Boolean(detail?.assigned_to) && !isAssignedToCurrentUser;
   const hasPendingReconsideration = Boolean(
      detail?.reconsideration && !detail.reconsideration.outcome,
   );
   const isReconsiderationAction =
      decisionAction === "UPHOLD_RECONSIDERATION" ||
      decisionAction === "REVERSE_RECONSIDERATION";
   const isBusy = Boolean(pendingOperation);
   const selectedActionDetail = decisionAction ? ACTION_DETAILS[decisionAction] : null;
   const isRemovedDecision = detail?.safety_decision?.action === "REMOVE";
   const canConsiderAccountAction =
      !isActiveCase &&
      isRemovedDecision &&
      detail?.account_enforcement_available === true &&
      !detail?.account_enforcement;
   const openedFromHistory = searchParams.get("source") === "history";
   const hasQueueResults = queue.results.length > 0;
   const isInitialQueueLoading = queueLoading && !hasQueueResults && !queueError;

   if (accessRevoked) {
      return (
         <div className="safety-review-panel">
            <div className="safety-state" role="alert">
               <p>Platform Safety access is no longer available.</p>
            </div>
         </div>
      );
   }

   return (
      <div className="safety-review-panel">
         <nav className="safety-view-nav" aria-label="Safety Review sections">
            {[
               ["content", "Content Moderation"],
               ["accounts", "Account Enforcement"],
            ].map(([key, label]) => (
               <Link
                  key={key}
                  to={`/management/safety?${safetyViewParams(key)}`}
                  aria-current={view === key ? "page" : undefined}
                  onClick={(event) => {
                     if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
                     event.preventDefault();
                     if (view !== key) goToSafetyLocation(safetyViewParams(key));
                  }}
               >
                  {label}
               </Link>
            ))}
         </nav>
         {view === "accounts" ? (
            <>
               <p className="safety-view-description">Manage existing Community warnings and restrictions, and review requests about those actions. New warnings and restrictions are issued from eligible content moderation decisions.</p>
               <CommunityAccountEnforcementPanel
                  safetyFetch={safetyFetch}
                  canLeaveReview={canLeaveReview}
                  onDraftChange={setAccountDraft}
                  onBusyChange={setAccountBusy}
               />
            </>
         ) : (
            <>
         <p className="safety-view-description">Review reports about discussions, comments, and evidence. Safety decisions address Community rule violations, not whether a claim is true or false.</p>
         <div className="safety-toolbar">
            <div className="safety-toolbar-summary" role="status" aria-live="polite">
               <h3
                  id="safety-queue-heading"
                  ref={queueHeadingRef}
                  className="safety-toolbar-kicker"
                  tabIndex="-1"
               >
                  Cases to review
               </h3>
               <strong>
                  {queueError
                     ? "Cases unavailable"
                     : isInitialQueueLoading
                       ? "Loading active cases"
                       : `${queue.count} ${queue.count === 1 ? "case" : "cases"}${Object.values(filters).some(Boolean) ? " match your filters" : " to review"}`}
               </strong>
               <span>{queueLoading ? "Updating cases…" : "Review reports and see who is assigned."}</span>
               {Object.values(filters).some(Boolean) && (
                  <Button type="button" variant="ghost" density="compact" disabled={queueLoading || navigationBusy} onClick={handleClearFilters}>
                     Clear filters
                  </Button>
               )}
            </div>

            <div className="safety-filter-grid">
               <label>
                  <span>Content type</span>
                  <Select density="standard" value={filters.target_type} disabled={queueLoading || navigationBusy} onChange={(event) => handleFilterChange("target_type", event.target.value)}>
                     <option value="">All content types</option>
                     {Object.entries(CONTENT_TYPES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </Select>
               </label>
               <label>
                  <span>Status</span>
                  <Select
                     density="standard"
                     value={filters.status}
                     disabled={queueLoading || navigationBusy}
                     onChange={(event) => handleFilterChange("status", event.target.value)}
                  >
                     {STATUS_OPTIONS.map((value) => (
                        <option key={value || "ALL"} value={value}>
                           {value ? safetyCaseStatusLabel(value) : "All active statuses"}
                        </option>
                     ))}
                  </Select>
               </label>

               <label>
                  <span>Assigned to</span>
                  <Select
                     density="standard"
                     value={filters.assigned}
                     disabled={queueLoading || navigationBusy}
                     onChange={(event) => handleFilterChange("assigned", event.target.value)}
                  >
                     {ASSIGNMENT_OPTIONS.map((option) => (
                        <option key={option.value || "ALL"} value={option.value}>
                           {option.label}
                        </option>
                     ))}
                  </Select>
               </label>

               <Button
                  type="button"
                  variant="secondary"
                  density="standard"
                  className="safety-refresh-button"
                  disabled={queueLoading || navigationBusy}
                  onClick={() => requestQueueRefresh({ clearMessages: true })}
                  leadingIcon={<Icons name="refresh-cw" size={15} />}
               >
                  Refresh
               </Button>
            </div>
         </div>

         {notice && (
            <div className="safety-notice" role="status" aria-live="polite">
               <Icons name="info" size={17} />
               <span>{notice}</span>
            </div>
         )}

         {actionError && (
            <div className="safety-error" role="alert">
               <Icons name="alert-circle" size={17} />
               <div>
                  <strong>Action unavailable</strong>
                  <span>{actionError}</span>
               </div>
            </div>
         )}

         <div className={`safety-workspace-grid ${selectedCaseId ? "has-selection" : ""}`}>
            <section className="safety-queue" aria-labelledby="safety-queue-heading" aria-busy={queueLoading}>
               {queueError && (
                  <div className="safety-contained-error" role="alert">
                     <strong>Safety queue unavailable</strong>
                     <span>{queueError}</span>
                     <Button type="button" variant="secondary" density="compact" onClick={handleQueueRetry}>
                        Retry
                     </Button>
                  </div>
               )}

               {isInitialQueueLoading ? (
                  <div className="safety-state" role="status">
                     <Icons name="loader" size={20} className="safety-spinner" />
                     <span>Loading active Safety cases…</span>
                  </div>
               ) : !queueError && !hasQueueResults ? (
                  <div className="safety-state">
                     <Icons name="shield-check" size={23} />
                     <h4>{Object.values(filters).some(Boolean) ? "No matching cases" : "No active cases"}</h4>
                     <p>{Object.values(filters).some(Boolean) ? "Try changing or clearing your filters." : "There are no active content cases to review."}</p>
                  </div>
               ) : (
                  <ul className="safety-case-list">
                     {queue.results.map((caseItem) => {
                        const isSelected = selectedCaseId === caseItem.id;
                        const reasonSummary = Array.isArray(caseItem.report_reason_summary)
                           ? caseItem.report_reason_summary
                           : [];

                        return (
                           <li key={caseItem.id} className="safety-case-item">
                              <button
                                 type="button"
                                 className={`safety-case-row ${isSelected ? "selected" : ""}`}
                                 aria-pressed={isSelected}
                                 aria-controls="safety-case-detail"
                                 disabled={navigationBusy}
                                 onClick={() => handleSelectCase(caseItem.id)}
                              >
                                 <span className="safety-case-row-top">
                                    <SafetyContentType type={caseItem.safety_target_type || caseItem.target?.type} />
                                    <span className={`safety-status status-${String(caseItem.status).toLowerCase()}`}>
                                       {safetyCaseStatusLabel(caseItem.status, caseItem.removal_review_requested)}
                                    </span>
                                    {isSelected && <span className="safety-selected-label">Selected</span>}
                                 </span>

                                 <strong>{getCaseTitle(caseItem)}</strong>

                                 <span className="safety-case-context">
                                    {caseItem.safety_target_type === "EVIDENCE" ? "Submitted by" : "Posted by"} {getTargetOwnerLabel(caseItem)}
                                 </span>
                                 {caseItem.removal_review_requested && <span className="safety-case-context">Content removal review</span>}

                                 <span className="safety-reason-summary">
                                    {reasonSummary.length > 0
                                       ? (caseItem.removal_review_requested ? "Original reports: " : "Reported for: ") + reasonSummary
                                            .map((reason) => `${reason.reason_label}: ${reason.count}`)
                                            .join(" · ")
                                       : caseItem.source === "MODERATOR"
                                          ? "Flagged directly by Platform Staff"
                                          : "No pending reports"}
                                 </span>

                                 <span className="safety-case-row-meta">
                                    <span>
                                       {caseItem.source === "MODERATOR"
                                          ? "Staff Safety flag"
                                          : `${caseItem.report_count} ${caseItem.report_count === 1 ? "report" : "reports"}`}
                                    </span>
                                    <span>{getAssignmentLabel(caseItem, currentUserId)}</span>
                                    <span>Created {formatDateTime(caseItem.created_at)}</span>
                                    <span>Updated {formatDateTime(caseItem.updated_at)}</span>
                                 </span>
                              </button>
                           </li>
                        );
                     })}
                  </ul>
               )}
            </section>

            <section
               ref={detailRegionRef}
               id="safety-case-detail"
               className="safety-detail"
               aria-label="Safety case detail"
               aria-busy={detailLoading}
               tabIndex="-1"
            >
               {selectedCaseId && (
                  <Button
                     type="button"
                     variant="ghost"
                     density="compact"
                     className="safety-return-to-queue"
                     leadingIcon={<Icons name="arrow-left" size={15} />}
                     disabled={navigationBusy}
                     onClick={handleReturnToQueue}
                  >
                     Back to Safety Review
                  </Button>
               )}

               {detailError ? (
                  <div
                     ref={detailErrorRef}
                     className="safety-contained-error"
                     role="alert"
                     tabIndex="-1"
                  >
                     <strong>Case detail unavailable</strong>
                     <span>{detailError}</span>
                     {detailUnavailable ? (
                        <Button
                           type="button"
                           variant="ghost"
                           density="compact"
                           leadingIcon={<Icons name="arrow-left" size={15} />}
                           onClick={handleReturnToQueue}
                        >
                           Back to Safety Review
                        </Button>
                     ) : (
                        <Button
                           type="button"
                           variant="secondary"
                           density="compact"
                           onClick={handleDetailRetry}
                        >
                           Retry
                        </Button>
                     )}
                  </div>
               ) : !selectedCaseId ? (
                  <div className="safety-state safety-detail-empty">
                     <Icons name="shield" size={24} />
                     <h3>No case selected</h3>
                     <p>Select an active case from the queue to begin review.</p>
                  </div>
               ) : detailLoading ? (
                  <div className="safety-state" role="status">
                     <Icons name="loader" size={20} className="safety-spinner" />
                     <span>Loading Safety case detail…</span>
                  </div>
               ) : detail ? (
                  <div className="safety-detail-content">
                     <header className="safety-detail-header">
                        <div className="safety-detail-heading-copy">
                           <SafetyContentType className="safety-detail-eyebrow" type={detail.safety_target_type || detail.target?.type} suffix=" review" />
                           <h3 id="safety-case-detail-heading" ref={detailHeadingRef} tabIndex="-1">
                              {getCaseTitle(detail)}
                           </h3>
                           <span className="safety-case-id">Case {detail.id}</span>
                        </div>

                        <div className="safety-detail-badges">
                           <span className={`safety-status status-${String(detail.status).toLowerCase()}`}>
                              Status: {safetyCaseStatusLabel(detail.status, detail.removal_review_requested)}
                           </span>
                        </div>
                     </header>

                     <dl className="safety-case-facts">
                        <div>
                           <dt>Assigned to</dt>
                           <dd>{getAssignmentLabel(detail, currentUserId)}</dd>
                        </div>
                        <div>
                           <dt>Source</dt>
                           <dd>{formatLabel(detail.source)}</dd>
                        </div>
                        <div>
                           <dt>Created</dt>
                           <dd>{formatDateTime(detail.created_at)}</dd>
                        </div>
                        <div>
                           <dt>Last updated</dt>
                           <dd>{formatDateTime(detail.updated_at)}</dd>
                        </div>
                     </dl>

                     <section className="safety-detail-section">
                        <div className="safety-subheading-row safety-major-section-heading">
                           <div>
                              <h4>Reported content</h4>
                              <p>Community content associated with this safety case.</p>
                           </div>
                           {detail.thread?.id && (
                              <Link
                                 to={`/thread/detail/${detail.thread.id}`}
                                 className="safety-thread-link"
                                 target="_blank"
                                 rel="noopener noreferrer"
                              >
                                 Open discussion
                                 <Icons name="external-link" size={14} />
                              </Link>
                           )}
                        </div>

                        <div className="safety-thread-context">
                           <p>{detail.target?.excerpt || "Content excerpt unavailable."}</p>
                           {detail.partner_content && <PartnerReviewContext key={detail.id} detail={detail} />}
                           <dl className="safety-thread-provenance">
                              <div>
                                 <dt>Content type</dt>
                                 <dd>{safetyContentLabel(detail.target?.type || detail.safety_target_type)}</dd>
                              </div>
                              <div>
                                 <dt>{detail.target?.type === "EVIDENCE" ? "Submitted by" : "Posted by"}</dt>
                                 <dd>{getTargetOwnerLabel(detail)}</dd>
                              </div>
                              {!detail.partner_content && <div>
                                 <dt>Related discussion</dt>
                                 <dd>{detail.thread?.claim?.context_text || detail.thread?.caption || "Unavailable"}</dd>
                              </div>}
                           </dl>
                        </div>
                     </section>

                     <section className="safety-detail-section">
                        <div className="safety-subheading-row safety-major-section-heading">
                           <div>
                              <h4>{detail.source === "MODERATOR" ? "Staff flag" : "Reports"}</h4>
                              <p>
                                 {detail.source === "MODERATOR"
                                    ? "This case was flagged directly by Platform Staff. The recorded reason and context appear in Case history."
                                    : `${detail.report_count} case-specific ${detail.report_count === 1 ? "report" : "reports"}`}
                              </p>
                           </div>
                        </div>

                        {Array.isArray(detail.reports) && detail.reports.length > 0 ? (
                           <ul className="safety-report-list">
                              {detail.reports.map((report) => (
                                 <li key={report.id}>
                                    <div>
                                       <span className="safety-report-reason-heading">
                                          <strong>{report.reason_label || formatLabel(report.reason)}</strong>
                                          {isSensitiveReportReason(report.reason) && (
                                             <span className="safety-sensitive-report-badge">Sensitive safety report</span>
                                          )}
                                       </span>
                                       <time dateTime={report.reported_at}>{formatDateTime(report.reported_at)}</time>
                                    </div>
                                    <p>{report.notes || "No additional report notes were provided."}</p>
                                 </li>
                              ))}
                           </ul>
                        ) : (
                           <p className="safety-inline-empty">
                              {detail.source === "MODERATOR"
                                 ? "No Community report is associated with this staff-created Safety case."
                                 : "No report details are associated with this case."}
                           </p>
                        )}
                     </section>

                     {detail.reconsideration ? (
                        <section className="safety-detail-section">
                           <div className="safety-subheading-row safety-major-section-heading">
                              <div>
                                 <h4>Content removal review request</h4>
                                 <p>Review the content owner's request against the original Safety decision.</p>
                              </div>
                           </div>

                           <div className="safety-reconsideration-card">
                              <span className="safety-reconsideration-label">
                                 {detail.reconsideration.outcome
                                    ? ({ UPHELD: "Removal kept", REVERSED: partnerSafetyReversalLabel(detail.safety_target_type) }[detail.reconsideration.outcome] || formatLabel(detail.reconsideration.outcome))
                                    : "Awaiting decision"}
                              </span>
                              <blockquote>{detail.reconsideration.request_statement}</blockquote>
                              <small>
                                 Submitted {formatDateTime(detail.reconsideration.submitted_at)}
                              </small>

                              <dl className="safety-thread-provenance safety-reconsideration-original">
                                 <div>
                                    <dt>Original rule violation</dt>
                                    <dd>
                                       {detail.reconsideration.original_decision?.violation_title || "Not recorded"}
                                    </dd>
                                 </div>
                                 <div>
                                    <dt>Original policy</dt>
                                    <dd>
                                       {detail.reconsideration.original_decision?.policy_title || "Community Guidelines"}
                                       {detail.reconsideration.original_decision?.policy_version
                                          ? ` · Version ${detail.reconsideration.original_decision.policy_version}`
                                          : ""}
                                    </dd>
                                 </div>
                                 <div>
                                    <dt>Original decision date</dt>
                                    <dd>{formatDateTime(detail.reconsideration.original_decision?.decided_at)}</dd>
                                 </div>
                              </dl>

                              <div className="safety-reconsideration-original-reason">
                                 <strong>Original explanation</strong>
                                 <p>{detail.reconsideration.original_decision?.rationale || "No explanation recorded."}</p>
                              </div>
                           </div>
                        </section>
                     ) : null}

                     <section className="safety-action-section" aria-labelledby="safety-actions-heading">
                        <div className="safety-subheading-row safety-major-section-heading">
                           <div>
                              <h4 id="safety-actions-heading">
                                 {hasPendingReconsideration ? "Content removal review decision" : "Safety actions"}
                              </h4>
                              <p>
                                 {hasPendingReconsideration
                                    ? "Decide whether the original removal should remain in place or be reversed."
                                    : "Actions apply to this Platform Safety case, not a factual verdict."}
                              </p>
                           </div>
                        </div>

                        {!isActiveCase ? (
                           <div className="safety-complete-state" role="status">
                              <Icons name="check-circle" size={18} />
                              <div>
                                 <strong>Review completed</strong>
                                 <span>
                                    {isRemovedDecision
                                       ? "This case is closed. A warning or restriction is a separate, optional decision when available."
                                       : "This case is no longer active and has no further Safety controls."}
                                 </span>
                              </div>
                           </div>
                        ) : !detail.assigned_to ? (
                           <div className="safety-assignment-action">
                              <p>Assign this case to yourself before making a Safety decision.</p>
                              <Button
                                 type="button"
                                 variant="primary"
                                 density="comfortable"
                                 disabled={navigationBusy}
                                 loading={pendingOperation?.kind === "claim"}
                                 loadingLabel="Assigning…"
                                 onClick={handleClaim}
                              >
                                 Assign to me
                              </Button>
                           </div>
                        ) : isAssignedToAnother ? (
                           <div className="safety-assignment-locked">
                              <Icons name="lock" size={17} />
                              <span>{getAssignmentLabel(detail, currentUserId)}. Only the assigned reviewer can make a decision.</span>
                           </div>
                        ) : (
                           <>
                              <div className="safety-owner-row">
                                 <span>
                                    <Icons name="user-check" size={16} />
                                    Assigned to you
                                 </span>

                                 {confirmingRelease ? (
                                    <div className="safety-release-confirm">
                                       <span>Return this case to the review list?</span>
                                       <Button
                                          ref={releaseCancelRef}
                                          type="button"
                                          variant="secondary"
                                          density="standard"
                                          disabled={navigationBusy}
                                          onClick={handleCancelReleaseConfirmation}
                                       >
                                          Cancel
                                       </Button>
                                       <Button
                                          type="button"
                                          variant="primary"
                                          density="standard"
                                          disabled={navigationBusy}
                                          loading={pendingOperation?.kind === "release"}
                                          loadingLabel="Unassigning…"
                                          onClick={handleRelease}
                                       >
                                          Unassign case
                                       </Button>
                                    </div>
                                 ) : (
                                    <Button
                                       ref={releaseTriggerRef}
                                       type="button"
                                       variant="secondary"
                                       density="standard"
                                       disabled={isBusy || Boolean(decisionAction)}
                                       onClick={handleOpenReleaseConfirmation}
                                    >
                                       Unassign case
                                    </Button>
                                 )}
                              </div>

                              {!decisionAction ? (
                                 hasPendingReconsideration ? (
                                    <div className="safety-decision-options">
                                       <Button
                                          ref={upholdReconsiderationRef}
                                          type="button"
                                          variant="secondary"
                                          density="comfortable"
                                          disabled={isBusy || confirmingRelease}
                                          onClick={() => handleOpenDecision("UPHOLD_RECONSIDERATION")}
                                       >
                                          Keep content removed
                                       </Button>
                                       <Button
                                          ref={reverseReconsiderationRef}
                                          type="button"
                                          variant="primary"
                                          density="comfortable"
                                          disabled={isBusy || confirmingRelease}
                                          onClick={() => handleOpenDecision("REVERSE_RECONSIDERATION")}
                                       >
                                          {isPartnerSafetyTarget(detail.safety_target_type) ? "Reverse removal" : "Restore content"}
                                       </Button>
                                    </div>
                                 ) : (
                                    <div className="safety-decision-options">
                                       <Button
                                          ref={dismissActionRef}
                                          type="button"
                                          variant="secondary"
                                          density="comfortable"
                                          disabled={isBusy || confirmingRelease}
                                          onClick={() => handleOpenDecision("DISMISS")}
                                       >
                                          Dismiss case
                                       </Button>
                                       <Button
                                          ref={removeActionRef}
                                          type="button"
                                          variant="destructive"
                                          density="comfortable"
                                          disabled={isBusy || confirmingRelease}
                                          onClick={() => handleOpenDecision("REMOVE")}
                                       >
                                          Remove content
                                       </Button>
                                    </div>
                                 )
                              ) : (
                                 <form className="safety-decision-form" onSubmit={handleDecisionSubmit}>
                                    <div className="safety-decision-summary">
                                       <strong>{selectedActionDetail.confirmation}</strong>
                                       <p id="safety-decision-consequence">{selectedActionDetail.consequence}</p>
                                    </div>

                                    {decisionAction === "REMOVE" && (
                                       <div className="safety-removal-details">
                                          <label htmlFor="safety-violation-code">
                                             Confirmed Community Guidelines violation *
                                          </label>
                                          <Select
                                             id="safety-violation-code"
                                             density="standard"
                                             value={decisionViolationCode}
                                             required
                                             disabled={navigationBusy}
                                             onChange={(event) => {
                                                setDecisionViolationCode(event.target.value);
                                                setActionError("");
                                             }}
                                          >
                                             <option value="">Select a rule</option>
                                             {(detail.community_policy?.rules || []).map((rule) => (
                                                <option key={rule.code} value={rule.code}>
                                                   {rule.title}
                                                </option>
                                             ))}
                                          </Select>
                                          <p className="safety-policy-helper">
                                             Choose the rule Platform Safety actually confirmed, not simply the concern a reporter selected.{" "}
                                             <Link to="/community-guidelines" target="_blank" rel="noopener noreferrer">
                                                Read Community Guidelines
                                             </Link>
                                          </p>

                                          <fieldset className="safety-report-confirmation">
                                             <legend>Which reports identified this issue?</legend>
                                             <p>
                                                Select only reports that materially identified the confirmed issue.
                                                It is valid to select none.
                                             </p>
                                             <div className="safety-report-confirmation-list">
                                                {(detail.reports || []).map((report) => {
                                                   const reportId = String(report.id);
                                                   return (
                                                      <label key={report.id}>
                                                         <input
                                                            type="checkbox"
                                                            checked={confirmedReportIds.includes(reportId)}
                                                            disabled={navigationBusy}
                                                            onChange={() => toggleConfirmedReport(reportId)}
                                                         />
                                                         <span>
                                                            <strong>{report.reason_label || formatLabel(report.reason)}</strong>
                                                            {isSensitiveReportReason(report.reason) && (
                                                               <small className="safety-sensitive-report-inline">
                                                                  Sensitive safety report
                                                               </small>
                                                            )}
                                                            <small>
                                                               {report.notes || "No additional report notes were provided."}
                                                            </small>
                                                         </span>
                                                      </label>
                                                   );
                                                })}
                                             </div>
                                          </fieldset>
                                       </div>
                                    )}

                                    <label htmlFor="safety-moderator-notes">
                                       {isReconsiderationAction
                                          ? "Reason for your decision"
                                          : "Decision explanation"}{" "}
                                       {selectedActionDetail.notesRequired ? "(required)" : "(optional)"}
                                    </label>
                                    <p className="safety-decision-explanation-helper">
                                       This explanation is shown to affected users. Keep it concise and do not include internal-only details.
                                    </p>
                                    <Textarea
                                       ref={decisionNotesRef}
                                       id="safety-moderator-notes"
                                       density="standard"
                                       value={decisionNotes}
                                       maxLength={2000}
                                       required={selectedActionDetail.notesRequired}
                                       aria-describedby="safety-decision-consequence safety-notes-count"
                                       disabled={navigationBusy}
                                       rows={5}
                                       onChange={(event) => setDecisionNotes(event.target.value)}
                                    />
                                    <span id="safety-notes-count" className="safety-notes-count">
                                       {decisionNotes.length}/2000
                                    </span>

                                    <div className="safety-decision-controls">
                                       <Button
                                          type="button"
                                          variant="secondary"
                                          density="standard"
                                          disabled={navigationBusy}
                                          onClick={handleCancelDecision}
                                       >
                                          Cancel
                                       </Button>
                                       <Button
                                          type="submit"
                                          variant={
                                             decisionAction === "REMOVE"
                                                ? "destructive"
                                                : decisionAction === "DISMISS" ||
                                                    decisionAction === "REVERSE_RECONSIDERATION"
                                                  ? "primary"
                                                  : "secondary"
                                          }
                                          density="comfortable"
                                          disabled={navigationBusy}
                                          loading={pendingOperation?.kind === "action"}
                                          loadingLabel="Submitting…"
                                       >
                                          {`Confirm ${selectedActionDetail.label.toLowerCase()}`}
                                       </Button>
                                    </div>
                                 </form>
                              )}
                           </>
                        )}
                     </section>

                     {canConsiderAccountAction && !showAccountActionForm ? (
                        <section className="safety-account-action-card">
                           <div className="safety-subheading-row">
                              <div>
                                 <h4>Content removal recorded</h4>
                                 <p>
                                    This Safety case is complete. A separate Community account
                                    action is optional and can also be considered later from
                                    Safety History.
                                 </p>
                              </div>
                           </div>
                           <div className="safety-decision-options">
                              <Button
                                 type="button"
                                 variant="secondary"
                                 density="comfortable"
                                 onClick={() => {
                                    if (openedFromHistory) {
                                       navigate("/management/safety/audit");
                                    } else {
                                       handleReturnToQueue();
                                    }
                                 }}
                              >
                                 Finish review
                              </Button>
                              <Button
                                 type="button"
                                 variant="primary"
                                 density="comfortable"
                                 onClick={() => setShowAccountActionForm(true)}
                              >
                                 Consider account action
                              </Button>
                           </div>
                        </section>
                     ) : null}

                     {(!canConsiderAccountAction || showAccountActionForm) ? (
                        <SafetyAccountActionForm
                           detail={detail}
                           safetyFetch={safetyFetch}
                           onBusyChange={setAccountBusy}
                           onDraftChange={setAccountDraft}
                           onUpdated={(accountEnforcement) => {
                              setAccountDraft(false);
                              setShowAccountActionForm(false);
                              setDetail((current) =>
                                 current
                                    ? {
                                         ...current,
                                         account_enforcement: accountEnforcement,
                                      }
                                    : current,
                              );
                           }}
                        />
                     ) : null}

                     <section className="safety-detail-section">
                        <div className="safety-subheading-row safety-major-section-heading">
                           <div>
                              <h4>Case history</h4>
                              <p>Recent actions and changes to this case.</p>
                           </div>
                        </div>

                        {Array.isArray(detail.events) && detail.events.length > 0 ? (
                           <details className="safety-history-disclosure">
                              <summary>
                                 <span>Case activity</span>
                                 <span>{detail.events.length} {detail.events.length === 1 ? "event" : "events"}</span>
                              </summary>
                              <ol className="safety-event-list">
                                 {detail.events.map((event, index) => (
                                    <li key={`${event.event_type}-${event.created_at}-${index}`}>
                                       <span className="safety-event-marker" aria-hidden="true" />
                                       <div>
                                          <div className="safety-event-heading">
                                             <strong>{event.event_type === "CASE_CLAIMED" ? "Case assigned" : formatLabel(event.event_type)}</strong>
                                             <time dateTime={event.created_at}>{formatDateTime(event.created_at)}</time>
                                          </div>
                                          <p>
                                             Performed by: {event.actor?.username ? `@${event.actor.username}` : "User not displayed"}
                                          </p>
                                          {(event.from_status || event.to_status) && (
                                             <p>
                                                Status change: {event.from_status ? safetyCaseStatusLabel(event.from_status) : "None"} → {event.to_status ? safetyCaseStatusLabel(event.to_status) : "None"}
                                             </p>
                                          )}
                                          {event.reason_code && <p>Reason: {{
                                             RECONSIDERATION_REQUESTED: "Content removal review requested",
                                             RECONSIDERATION_REVIEW_STARTED: "Content removal review started",
                                             RECONSIDERATION_REVERSED: partnerSafetyReversalLabel(detail.safety_target_type),
                                             RECONSIDERATION_UPHELD: "Removal kept",
                                          }[event.reason_code] || formatLabel(event.reason_code)}</p>}
                                          {event.notes && <p>Notes: {event.notes}</p>}
                                       </div>
                                    </li>
                                 ))}
                              </ol>
                           </details>
                        ) : (
                           <p className="safety-inline-empty">No moderation history is available.</p>
                        )}
                     </section>
                  </div>
               ) : null}
            </section>
         </div>
            </>
         )}
      </div>
   );
}

export default SafetyReviewPanel;
