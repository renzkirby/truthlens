import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useCallback, useEffect, useRef, useState } from "react";

import Icons from "../components/Icons.jsx";
import CommunityReportDialog from "../components/community/CommunityReportDialog.jsx";
import PartnerAffiliations from "../components/partners/PartnerAffiliations.jsx";
import RichTextEditor from "../components/richtext/RichTextEditor.jsx";
import RichTextRenderer from "../components/richtext/RichTextRenderer.jsx";
import { useAuth } from "../hooks/useAuth";
import { useNotification } from "../hooks/useNotification";
import {
   communityRestrictionSummary,
   useCommunityAccess,
} from "../hooks/useCommunityAccess";
import { buildApiUrl, resolveApiEndpoint } from "../utils/api";
import timeAgo from "../utils/timeAgo";
import { getEffectiveVerdict } from "../utils/verdict";
import { userFacingErrorMessage } from "../utils/userFacingError";
import {
   TOPIC_ALL,
   TOPIC_FILTERS,
} from "./communityFeedFilters.js";

import "./CommunityFeed.css";
import PartnerPostCard from "../components/partners/PartnerPostCard";
import { buildMixedFeedQuery, normalizeMixedFeed, feedItemKey } from "../utils/partnerPublishing";

const ASSESSMENT_SOURCES = { ALL: "ALL", HUMAN: "human", AI: "ai" };
const CATEGORIES = { ALL: "ALL", TEXT: "TEXT", IMAGE: "IMAGE", VIDEO: "VIDEO", FILE: "FILE", URL: "URL" };

const CATEGORY_FILTERS = [
   { value: CATEGORIES.ALL, label: "All formats", icon: null },
   { value: CATEGORIES.TEXT, label: "Text", icon: "file-text" },
   { value: CATEGORIES.IMAGE, label: "Images", icon: "image" },
   { value: CATEGORIES.FILE, label: "Files", icon: "paperclip" },
   { value: CATEGORIES.URL, label: "Links", icon: "link" },
];

const ASSESSMENT_FILTERS = [
   { value: ASSESSMENT_SOURCES.ALL, label: "All Reviews" },
   { value: ASSESSMENT_SOURCES.HUMAN, label: "Human Review" },
   { value: ASSESSMENT_SOURCES.AI, label: "AI Analysis" },
];

const FEED_KIND_FILTERS = [
   { value: "all", label: "All content" },
   { value: "discussions", label: "Discussions" },
   { value: "partner_posts", label: "Partner posts" },
];

const SORT_OPTIONS = [
   { value: "newest", label: "Latest" },
   { value: "oldest", label: "Oldest" },
];

function normalizeComparableText(value) {
   return typeof value === "string" ? value.trim().replace(/\s+/g, " ").toLocaleLowerCase() : "";
}

function getClaimMediaAlt(claimText) {
   if (!claimText) return "Media attached to this discussion";
   const compactText = claimText.trim().replace(/\s+/g, " ");
   const boundedText = compactText.length > 140 ? `${compactText.slice(0, 137)}...` : compactText;
   return `Media attached to the claim: ${boundedText}`;
}

function moveMenuFocus(event, onClose) {
   const menuItems = Array.from(
      event.currentTarget.querySelectorAll('[role="menuitem"], [role="menuitemradio"]'),
   ).filter((item) => !item.disabled);
   if (!menuItems.length) return;

   const currentIndex = menuItems.indexOf(document.activeElement);
   let nextIndex = currentIndex;

   if (event.key === "ArrowDown") {
      event.preventDefault();
      nextIndex = currentIndex < menuItems.length - 1 ? currentIndex + 1 : 0;
   } else if (event.key === "ArrowUp") {
      event.preventDefault();
      nextIndex = currentIndex > 0 ? currentIndex - 1 : menuItems.length - 1;
   } else if (event.key === "Home") {
      event.preventDefault();
      nextIndex = 0;
   } else if (event.key === "End") {
      event.preventDefault();
      nextIndex = menuItems.length - 1;
   } else if (event.key === "Escape") {
      event.preventDefault();
      onClose();
      return;
   } else {
      return;
   }

   menuItems[nextIndex]?.focus();
}

function FeedSkeleton() {
   return (
      <div className="feed-skeleton-list" aria-hidden="true">
         {[1, 2, 3].map((item) => (
            <div key={item} className="feed-skeleton-card">
               <div className="feed-skeleton-header">
                  <div className="feed-skeleton-avatar" />
                  <div className="feed-skeleton-author">
                     <div className="feed-skeleton-line feed-skeleton-line--name" />
                     <div className="feed-skeleton-line feed-skeleton-line--time" />
                  </div>
               </div>
               <div className="feed-skeleton-content">
                  <div className="feed-skeleton-line" />
                  <div className="feed-skeleton-line feed-skeleton-line--wide" />
                  <div className="feed-skeleton-line feed-skeleton-line--short" />
               </div>
               <div className="feed-skeleton-assessment">
                  <div className="feed-skeleton-line feed-skeleton-line--name" />
                  <div className="feed-skeleton-badge" />
               </div>
            </div>
         ))}
      </div>
   );
}

function VerdictBadge({ verdict }) {
   const verdictClass = String(verdict || "UNVERIFIED").toLocaleLowerCase();
   return <span className={`feed-verdict feed-verdict--${verdictClass}`}>{verdict || "UNVERIFIED"}</span>;
}

function AssessmentSummary({ claim }) {
   const humanVerdict = claim?.human_verdict;
   const verdict = humanVerdict?.verdict || getEffectiveVerdict(claim) || "UNVERIFIED";
   const organization = humanVerdict?.organization;
   const verifiedEvidenceCount = claim?.verified_evidence_count ?? 0;

   if (humanVerdict) {
      const provenanceContent = organization ? (
         <>
            {organization.logo_url && (
               <img
                  className="feed-assessment-logo"
                  src={organization.logo_url}
                  alt={`${organization.name} logo`}
                  loading="lazy"
                  onError={(event) => {
                     event.currentTarget.hidden = true;
                  }}
               />
            )}
            <span>Reviewed by {organization.name}</span>
         </>
      ) : (
         <span>Human review</span>
      );

      return (
         <section className="feed-assessment" aria-label="Human review assessment">
            <div className="feed-assessment-heading">
               {organization?.slug ? (
                  <Link className="feed-provenance-link" to={`/community/partners/${encodeURIComponent(organization.slug)}`}>
                     {provenanceContent}
                  </Link>
               ) : (
                  <div className="feed-provenance">{provenanceContent}</div>
               )}
               <VerdictBadge verdict={verdict} />
            </div>
            <p className="feed-assessment-support">
               {verifiedEvidenceCount} verified evidence {verifiedEvidenceCount === 1 ? "item" : "items"}
            </p>
         </section>
      );
   }

   const confidence = claim?.consensus_score;
   return (
      <section className="feed-assessment" aria-label="AI analysis assessment">
         <div className="feed-assessment-heading">
            <div className="feed-provenance">
               <Icons name="cpu" size={18} aria-hidden="true" />
               <span>AI analysis</span>
            </div>
            <VerdictBadge verdict={verdict} />
         </div>
         <p className="feed-assessment-support feed-assessment-support--confidence">
            {confidence == null ? "Confidence unavailable" : `${confidence}% confidence`}
         </p>
         <p className="feed-assessment-summary">{claim?.ai_summary || "AI summary unavailable."}</p>
      </section>
   );
}

function MediaPreview({ thread, claimText, failed, onError }) {
   const mediaUrl = thread?.claim?.media_url;
   if (!mediaUrl) return null;

   if (failed) {
      return (
         <div className="feed-media-fallback" role="status">
            <Icons name="alert-circle" size={20} aria-hidden="true" />
            <span>Claim media could not be displayed.</span>
         </div>
      );
   }

   if (thread.claim.claim_type === CATEGORIES.VIDEO) {
      return (
         <div className="feed-media">
            <video
               className="feed-media-content"
               src={mediaUrl}
               controls
               preload="metadata"
               aria-label={getClaimMediaAlt(claimText)}
               onError={onError}
            />
         </div>
      );
   }

   return (
      <Link className="feed-media" to={`/thread/detail/${thread.id}`} aria-label="Open discussion media">
         <img
            className="feed-media-content"
            src={mediaUrl}
            alt={getClaimMediaAlt(claimText)}
            loading="lazy"
            onError={onError}
         />
      </Link>
   );
}

function CommunityFeed() {
   const navigate = useNavigate();
   const [searchParams] = useSearchParams();
   const { authFetch, user } = useAuth();
   const { addToast } = useNotification();
   const {
      identityEligible: canParticipateInCommunity,
      canContribute,
      accessStatus,
      restrictionEndsAt,
   } = useCommunityAccess();
   const restrictionSummary = communityRestrictionSummary(
      accessStatus,
      restrictionEndsAt,
   );
   const isPlatformStaff = Boolean(user?.community_identity?.platform_role);
   const threadsEndpoint = resolveApiEndpoint("THREADS");

   const [threads, setThreads] = useState([]);
   const [feedKind, setFeedKind] = useState("all");
   const [publicationRefresh,setPublicationRefresh] = useState(0);
   const feedEndpoint = buildApiUrl("community-feed/");
   const [loading, setLoading] = useState(false);
   const [hasMore, setHasMore] = useState(true);
   const [loadError, setLoadError] = useState(null);
   const [currentCursor, setCurrentCursor] = useState(null);
   const [activeTopic, setActiveTopic] = useState(TOPIC_ALL);
   const [activeAssessmentSource, setActiveAssessmentSource] = useState(ASSESSMENT_SOURCES.ALL);
   const [activeContentType, setActiveContentType] = useState(CATEGORIES.ALL);
   const [sortOrder, setSortOrder] = useState("newest");

   const [isFeedKindMenuOpen, setIsFeedKindMenuOpen] = useState(false);
   const [isTopicMenuOpen, setIsTopicMenuOpen] = useState(false);
   const [isAssessmentMenuOpen, setIsAssessmentMenuOpen] = useState(false);
   const [isSortMenuOpen, setIsSortMenuOpen] = useState(false);
   const [isFilterMenuOpen, setIsFilterMenuOpen] = useState(false);
   const [isMobileControlsOpen, setIsMobileControlsOpen] = useState(false);
   const [openMenuThreadId, setOpenMenuThreadId] = useState(null);
   const [editingThreadId, setEditingThreadId] = useState(null);
   const [editingCaption, setEditingCaption] = useState("");
   const [editingCaptionRich, setEditingCaptionRich] = useState(null);
   const [savingThreadId, setSavingThreadId] = useState(null);
   const [deletingThreadId, setDeletingThreadId] = useState(null);
   const [reportingThreadId, setReportingThreadId] = useState(null);
   const [sharingThreadId, setSharingThreadId] = useState(null);
   const [failedMediaIds, setFailedMediaIds] = useState(() => new Set());
   const [reportDialog, setReportDialog] = useState({ open: false, threadId: null, mode: "report" });
   const [deleteDialog, setDeleteDialog] = useState({ open: false, threadId: null, caption: "" });

   const observerTarget = useRef(null);
   const requestedPagesRef = useRef(new Set());
   const requestGenerationRef = useRef(0);
   const feedKindTriggerRef = useRef(null);
   const feedKindMenuRef = useRef(null);
   const topicTriggerRef = useRef(null);
   const topicMenuRef = useRef(null);
   const assessmentTriggerRef = useRef(null);
   const assessmentMenuRef = useRef(null);
   const sortTriggerRef = useRef(null);
   const sortMenuRef = useRef(null);
   const filterTriggerRef = useRef(null);
   const filterMenuRef = useRef(null);
   const mobileControlsTriggerRef = useRef(null);
   const mobileControlsMenuRef = useRef(null);
   const threadMenuRefs = useRef(new Map());
   const dialogRef = useRef(null);
   const dialogReturnFocusRef = useRef(null);
   const deleteCancelRef = useRef(null);
   const mainRef = useRef(null);

   const activeSearchTerm = (searchParams.get("q") || "").trim();
   const threadDetailUrl = (threadId) => `${threadsEndpoint}${threadId}/`;
   const communityReportsEndpoint = buildApiUrl("community-reports/");
   const isThreadOwner = (thread) => thread?.author?.id === user?.id;
   const restoreDialogFocus = useCallback((preferHeading = false) => {
      window.setTimeout(() => {
         const returnTarget = dialogReturnFocusRef.current;
         if (!preferHeading && returnTarget?.isConnected) returnTarget.focus();
         else mainRef.current?.focus();
      }, 0);
   }, []);

   const closeDeleteDialog = useCallback(() => {
      if (deletingThreadId) return;
      setDeleteDialog({ open: false, threadId: null, caption: "" });
      restoreDialogFocus();
   }, [deletingThreadId, restoreDialogFocus]);

   const closeReportDialog = useCallback(() => {
      if (reportingThreadId) return;
      setReportDialog({ open: false, threadId: null, mode: "report" });
      restoreDialogFocus();
   }, [reportingThreadId, restoreDialogFocus]);

   const closeFeedKindMenu = useCallback(() => {
      setIsFeedKindMenuOpen(false);
      window.setTimeout(() => feedKindTriggerRef.current?.focus(), 0);
   }, []);

   const closeTopicMenu = useCallback(() => {
      setIsTopicMenuOpen(false);
      window.setTimeout(() => topicTriggerRef.current?.focus(), 0);
   }, []);

   const closeAssessmentMenu = useCallback(() => {
      setIsAssessmentMenuOpen(false);
      window.setTimeout(() => assessmentTriggerRef.current?.focus(), 0);
   }, []);

   const closeSortMenu = useCallback(() => {
      setIsSortMenuOpen(false);
      window.setTimeout(() => sortTriggerRef.current?.focus(), 0);
   }, []);

   const closeFilterMenu = useCallback(() => {
      setIsFilterMenuOpen(false);
      window.setTimeout(() => filterTriggerRef.current?.focus(), 0);
   }, []);

   const closeMobileControls = useCallback(() => {
      setIsMobileControlsOpen(false);
      window.setTimeout(() => mobileControlsTriggerRef.current?.focus(), 0);
   }, []);

   const closeThreadMenu = useCallback(() => {
      const trigger = threadMenuRefs.current.get(openMenuThreadId);
      setOpenMenuThreadId(null);
      window.setTimeout(() => trigger?.focus(), 0);
   }, [openMenuThreadId]);

   useEffect(() => {
      const handleClickOutside = (event) => {
         if (!event.target.closest(".feed-thread-menu-wrap")) setOpenMenuThreadId(null);
         if (!event.target.closest(".feed-toolbar-kind")) setIsFeedKindMenuOpen(false);
         if (!event.target.closest(".feed-toolbar-topic")) setIsTopicMenuOpen(false);
         if (!event.target.closest(".feed-toolbar-review")) setIsAssessmentMenuOpen(false);
         if (!event.target.closest(".feed-toolbar-sort")) setIsSortMenuOpen(false);
         if (!event.target.closest(".feed-toolbar-filter")) setIsFilterMenuOpen(false);
         if (!event.target.closest(".feed-mobile-controls")) setIsMobileControlsOpen(false);
      };
      document.addEventListener("mousedown", handleClickOutside);
      return () => document.removeEventListener("mousedown", handleClickOutside);
   }, []);

   useEffect(() => {
      if (!isFeedKindMenuOpen) return;
      window.requestAnimationFrame(() => feedKindMenuRef.current?.querySelector('[role="menuitemradio"]')?.focus());
   }, [isFeedKindMenuOpen]);

   useEffect(() => {
      if (!isTopicMenuOpen) return;
      window.requestAnimationFrame(() => topicMenuRef.current?.querySelector('[role="menuitemradio"]')?.focus());
   }, [isTopicMenuOpen]);

   useEffect(() => {
      if (!isAssessmentMenuOpen) return;
      window.requestAnimationFrame(() =>
         assessmentMenuRef.current?.querySelector('[role="menuitemradio"]')?.focus(),
      );
   }, [isAssessmentMenuOpen]);

   useEffect(() => {
      if (!isSortMenuOpen) return;
      window.requestAnimationFrame(() => sortMenuRef.current?.querySelector('[role="menuitemradio"]')?.focus());
   }, [isSortMenuOpen]);

   useEffect(() => {
      if (!isFilterMenuOpen) return;
      window.requestAnimationFrame(() => filterMenuRef.current?.querySelector('[role="menuitemradio"]')?.focus());
   }, [isFilterMenuOpen]);

   useEffect(() => {
      if (!isMobileControlsOpen) return;
      window.requestAnimationFrame(() =>
         mobileControlsMenuRef.current?.querySelector('[role="menuitemradio"]')?.focus(),
      );
   }, [isMobileControlsOpen]);

   useEffect(() => {
      if (!openMenuThreadId) return;
      window.requestAnimationFrame(() => {
         document.querySelector(`#thread-actions-${openMenuThreadId} [role="menuitem"]`)?.focus();
      });
   }, [openMenuThreadId]);

   useEffect(() => {
      if (deleteDialog.open) window.requestAnimationFrame(() => deleteCancelRef.current?.focus());
   }, [deleteDialog.open]);

   useEffect(() => {
      if (!deleteDialog.open) return;

      const handleDialogKeyDown = (event) => {
         const deleteBusy = Boolean(deletingThreadId);

         if (event.key === "Escape") {
            if (deleteBusy) return;
            event.preventDefault();
            closeDeleteDialog();
            return;
         }
         if (event.key !== "Tab") return;

         const focusable = Array.from(
            dialogRef.current?.querySelectorAll(
               'button:not([disabled]), [href], [tabindex]:not([tabindex="-1"])',
            ) || [],
         );
         if (!focusable.length) {
            event.preventDefault();
            dialogRef.current?.focus();
            return;
         }

         const first = focusable[0];
         const last = focusable[focusable.length - 1];
         if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
         } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
         }
      };

      document.addEventListener("keydown", handleDialogKeyDown);
      return () => document.removeEventListener("keydown", handleDialogKeyDown);
   }, [closeDeleteDialog, deleteDialog.open, deletingThreadId]);

   const startEditThread = (event, thread) => {
      event.stopPropagation();
      if (!canContribute) {
         setOpenMenuThreadId(null);
         addToast({
            type: "info",
            message: restrictionSummary || "Community contribution access is restricted.",
         });
         return;
      }
      setEditingThreadId(thread.id);
      setEditingCaption(thread.caption || "");
      setEditingCaptionRich(thread.caption_rich || null);
      setOpenMenuThreadId(null);
   };

   const cancelEditThread = () => {
      setEditingThreadId(null);
      setEditingCaption("");
      setEditingCaptionRich(null);
   };

   const saveEditThread = async (event, threadId) => {
      event.stopPropagation();
      if (!canContribute) {
         cancelEditThread();
         addToast({
            type: "info",
            message: restrictionSummary || "Community contribution access is restricted.",
         });
         return;
      }
      if (!editingCaption.trim()) {
         addToast({ type: "warning", message: "Community context cannot be empty." });
         return;
      }

      try {
         setSavingThreadId(threadId);
         const updated = await authFetch(threadDetailUrl(threadId), {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ caption_rich: editingCaptionRich }),
         });
         setThreads((currentThreads) =>
            currentThreads.map((thread) =>
               thread.item_type !== "ORGANIZATION_POST" && thread.id === threadId
                  ? {
                       ...thread,
                       caption: updated?.caption ?? editingCaption.trim(),
                       caption_rich: updated?.caption_rich ?? editingCaptionRich,
                       status: updated?.status ?? thread.status,
                    }
                  : thread,
            ),
         );
         cancelEditThread();
         addToast({ type: "success", message: "Community context updated." });
      } catch (error) {
         addToast({ type: "error", message: userFacingErrorMessage(error, {
               fallback: "We couldn't update this discussion. Please try again.",
               notFoundMessage: "This discussion is no longer available.",
               conflictMessage: "This discussion changed. Refresh it before editing again.",
            }) });
      } finally {
         setSavingThreadId(null);
      }
   };

   const openDeleteDialog = (event, thread) => {
      event.stopPropagation();
      dialogReturnFocusRef.current = threadMenuRefs.current.get(thread.id);
      setDeleteDialog({ open: true, threadId: thread.id, caption: thread.caption || "this discussion" });
      setOpenMenuThreadId(null);
   };

   const confirmDeleteThread = async () => {
      const threadId = deleteDialog.threadId;
      if (!threadId) return;
      try {
         setDeletingThreadId(threadId);
         await authFetch(threadDetailUrl(threadId), { method: "DELETE" });
         setThreads((currentThreads) => currentThreads.filter((thread) => thread.item_type === "ORGANIZATION_POST" || thread.id !== threadId));
         setDeleteDialog({ open: false, threadId: null, caption: "" });
         restoreDialogFocus(true);
         addToast({ type: "success", message: "Discussion deleted." });
      } catch (error) {
         addToast({ type: "error", message: userFacingErrorMessage(error, {
               fallback: "We couldn't delete this discussion. Please try again.",
               notFoundMessage: "This discussion has already been removed.",
               conflictMessage: "This discussion changed before it could be deleted. Refresh Community and try again.",
            }) });
      } finally {
         setDeletingThreadId(null);
      }
   };

   const openReportDialog = (event, thread) => {
      event.stopPropagation();
      if (!thread?.id || isThreadOwner(thread) || !canParticipateInCommunity) return;
      dialogReturnFocusRef.current = threadMenuRefs.current.get(thread.id);
      setReportDialog({ open: true, threadId: thread.id, mode: "report" });
      setOpenMenuThreadId(null);
   };

   const openStaffFlagDialog = (event, thread) => {
      event.stopPropagation();
      if (!thread?.id || !isPlatformStaff) return;
      dialogReturnFocusRef.current = threadMenuRefs.current.get(thread.id);
      setReportDialog({ open: true, threadId: thread.id, mode: "staff-flag" });
      setOpenMenuThreadId(null);
   };

   const submitReportThread = async ({ reason, notes }) => {
      if (!reportDialog.threadId || !reason) return;

      try {
         setReportingThreadId(reportDialog.threadId);
         if (reportDialog.mode === "staff-flag") {
            const response = await authFetch(
               `${threadDetailUrl(reportDialog.threadId)}flag-for-safety-review/`,
               {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ reason, notes }),
               },
            );
            addToast({
               type: "success",
               message: response?.created
                  ? "Discussion flagged for Safety Review."
                  : "Discussion is already in Safety Review.",
            });
         } else {
            await authFetch(communityReportsEndpoint, {
               method: "POST",
               headers: { "Content-Type": "application/json" },
               body: JSON.stringify({
                  target_type: "THREAD",
                  thread_id: reportDialog.threadId,
                  reason,
                  notes,
               }),
            });
            addToast({ type: "success", message: "Report submitted for review." });
         }
         setReportDialog({ open: false, threadId: null, mode: "report" });
         restoreDialogFocus();
      } catch (error) {
         addToast({ type: "error", message: userFacingErrorMessage(error, {
               fallback: reportDialog.mode === "staff-flag"
                  ? "We couldn't flag this discussion for Safety Review. Please try again."
                  : "We couldn't submit this report. Please try again.",
               notFoundMessage: "This discussion is no longer available.",
            }) });
      } finally {
         setReportingThreadId(null);
      }
   };

   const shareThread = async (event, thread) => {
      event.stopPropagation();
      if (!thread?.id) return;
      const shareUrl = `${window.location.origin}/thread/detail/${thread.id}`;
      const shareText = thread?.caption?.trim() || "View this TruthLens discussion.";

      try {
         setSharingThreadId(thread.id);
         if (navigator.share) {
            await navigator.share({ title: "TruthLens discussion", text: shareText, url: shareUrl });
            addToast({ type: "success", message: "Discussion link shared." });
         } else if (navigator.clipboard?.writeText) {
            await navigator.clipboard.writeText(shareUrl);
            addToast({ type: "success", message: "Discussion link copied to clipboard." });
         } else addToast({ type: "warning", message: "Sharing is not supported in this browser." });
      } catch (error) {
         if (error?.name !== "AbortError") {
            addToast({ type: "error", message: userFacingErrorMessage(error, {
                  fallback: "We couldn't share this discussion.",
                  notFoundMessage: "This discussion is no longer available to share.",
               }) });
         }
      } finally {
         setSharingThreadId(null);
         setOpenMenuThreadId(null);
         window.setTimeout(() => threadMenuRefs.current.get(thread.id)?.focus(), 0);
      }
   };

   const fetchThreadsPage = useCallback(
      async (pageUrl = null, generation = requestGenerationRef.current) => {
         const pageKey = `${generation}:${pageUrl || "FIRST"}`;
         if (requestedPagesRef.current.has(pageKey)) return;

         try {
            requestedPagesRef.current.add(pageKey);
            setLoading(true);
            setLoadError(null);
            let url = pageUrl || feedEndpoint;
            if (!pageUrl) {
               const filters = {
                  searchTerm: activeSearchTerm,
                  sortOrder,
                  topic: activeTopic,
                  assessmentSource: activeAssessmentSource,
                  claimType: activeContentType,
               };
               const query = buildMixedFeedQuery(filters, feedKind);
               url = `${feedEndpoint}?${query}`;
            }

            const response = await authFetch(url, { method: "GET" });
            if (generation !== requestGenerationRef.current) return;
            const newThreads = normalizeMixedFeed(response);
            setThreads((currentThreads) => {
               const existingIds = new Set(currentThreads.map(feedItemKey));
               const uniqueIncoming = newThreads.filter((thread) => thread?.id && !existingIds.has(feedItemKey(thread)));
               return [...currentThreads, ...uniqueIncoming];
            });
            setCurrentCursor(response?.next || null);
            setHasMore(Boolean(response?.next));
         } catch (error) {
            if (generation !== requestGenerationRef.current) return;
            requestedPagesRef.current.delete(pageKey);
            console.error("Failed to fetch threads:", error);
            const message = userFacingErrorMessage(error, {
               fallback: "We couldn't load the community feed. Please try again.",
               permissionMessage: "Your account can't access the Community feed.",
               serviceMessage: "The Community feed is temporarily unavailable. Try again shortly.",
            });
            setLoadError(message);
            addToast({ type: "error", message });
         } finally {
            if (generation === requestGenerationRef.current) setLoading(false);
         }
      },
      [authFetch, addToast, feedEndpoint, feedKind, activeSearchTerm, sortOrder, activeTopic, activeAssessmentSource, activeContentType],
   );

   useEffect(() => {
      const generation = requestGenerationRef.current + 1;
      requestGenerationRef.current = generation;
      requestedPagesRef.current.clear();
      setThreads([]);
      setCurrentCursor(null);
      setHasMore(true);
      fetchThreadsPage(null, generation);
   }, [fetchThreadsPage, publicationRefresh]);

   useEffect(() => {
      if (
         !("IntersectionObserver" in window) ||
         !observerTarget.current ||
         loading ||
         !hasMore ||
         !currentCursor
      ) {
         return;
      }
      const observer = new IntersectionObserver(
         (entries) => {
            if (entries[0].isIntersecting && !loading && currentCursor) fetchThreadsPage(currentCursor, requestGenerationRef.current);
         },
         { rootMargin: "240px 0px", threshold: 0.01 },
      );
      observer.observe(observerTarget.current);
      return () => observer.disconnect();
   }, [loading, hasMore, currentCursor, fetchThreadsPage]);

   const handleThreadClick = (threadId, tab = null, options = { openEvidenceForm: false }) => {
      const params = new URLSearchParams();
      if (tab) params.set("tab", tab);
      if (options.openEvidenceForm) params.set("openForm", "evidence");
      const query = params.toString();
      const detailPath = `/thread/detail/${threadId}`;
      navigate(query ? `${detailPath}?${query}` : detailPath);
   };

   const selectFeedKind = (value) => {
      setFeedKind(value);
      if (value !== "discussions") {
         setActiveTopic(TOPIC_ALL);
         setActiveAssessmentSource(ASSESSMENT_SOURCES.ALL);
         setActiveContentType(CATEGORIES.ALL);
      }
      closeFeedKindMenu();
   };

   const selectTopic = (value) => {
      setActiveTopic(value);
      if (value !== TOPIC_ALL) setFeedKind("discussions");
      closeTopicMenu();
   };

   const selectAssessmentSource = (value) => {
      setActiveAssessmentSource(value);
      if (value !== ASSESSMENT_SOURCES.ALL) setFeedKind("discussions");
      closeAssessmentMenu();
   };

   const selectSortOrder = (value) => {
      setSortOrder(value);
      closeSortMenu();
   };

   const selectContentType = (value) => {
      setActiveContentType(value);
      if (value !== CATEGORIES.ALL) setFeedKind("discussions");
      closeFilterMenu();
   };

   const markMediaFailed = (threadId) => {
      setFailedMediaIds((currentIds) => new Set(currentIds).add(threadId));
   };

   const retryUrl = threads.length > 0 ? currentCursor : null;
   const activeFeedKindLabel = FEED_KIND_FILTERS.find((option) => option.value === feedKind)?.label || "All content";
   const activeTopicLabel = TOPIC_FILTERS.find((topic) => topic.value === activeTopic)?.label || "All Topics";
   const activeAssessmentLabel =
      ASSESSMENT_FILTERS.find((source) => source.value === activeAssessmentSource)?.label || "All Reviews";
   const activeSortLabel = SORT_OPTIONS.find((option) => option.value === sortOrder)?.label || "Latest";
   const desktopFilterCount = activeContentType === CATEGORIES.ALL ? 0 : 1;
   const hasActiveFilters =
      activeTopic !== TOPIC_ALL ||
      activeAssessmentSource !== ASSESSMENT_SOURCES.ALL ||
      activeContentType !== CATEGORIES.ALL;
   const mobileControlCount =
      (activeAssessmentSource === ASSESSMENT_SOURCES.ALL ? 0 : 1) +
      (sortOrder === "newest" ? 0 : 1) +
      (activeContentType === CATEGORIES.ALL ? 0 : 1);

   return (
      <div className={`feed-layout ${feedKind === "partner_posts" ? "feed-layout--partner-posts" : ""}`}>
         <main ref={mainRef} className="feed-container" aria-busy={loading} tabIndex="-1">
            <h1 className="feed-visually-hidden">Community</h1>

            {!canParticipateInCommunity && (
               <div className="feed-governance-notice" role="note">
                  <Icons name="shield-check" size={18} aria-hidden="true" />
                  <div>
                     <strong>Viewing Community in governance mode</strong>
                     <span>
                        Platform staff can inspect and share Community content, but this account does not
                        post, vote, report, or build Community reputation.
                     </span>
                  </div>
               </div>
            )}

            <section className="feed-controls" aria-label="Community feed controls">
               <div className="feed-toolbar">
                  <div className="feed-toolbar-control feed-toolbar-kind">
                     <button
                        ref={feedKindTriggerRef}
                        type="button"
                        className={`feed-toolbar-trigger ${feedKind !== "all" ? "is-active" : ""}`}
                        onClick={() => {
                           setIsTopicMenuOpen(false);
                           setIsAssessmentMenuOpen(false);
                           setIsSortMenuOpen(false);
                           setIsFilterMenuOpen(false);
                           setIsMobileControlsOpen(false);
                           setIsFeedKindMenuOpen((isOpen) => !isOpen);
                        }}
                        aria-haspopup="menu"
                        aria-expanded={isFeedKindMenuOpen}
                        aria-controls="community-content-menu"
                     >
                        <span className="feed-control-trigger-label">{activeFeedKindLabel}</span>
                        <Icons name="chevron-down" size={15} aria-hidden="true" />
                     </button>

                     {isFeedKindMenuOpen && (
                        <div
                           ref={feedKindMenuRef}
                           id="community-content-menu"
                           className="feed-popup-menu feed-toolbar-menu feed-content-menu"
                           role="menu"
                           aria-label="Filter by content type"
                           onKeyDown={(event) => moveMenuFocus(event, closeFeedKindMenu)}
                        >
                           {FEED_KIND_FILTERS.map((option) => (
                              <button
                                 key={option.value}
                                 type="button"
                                 role="menuitemradio"
                                 aria-checked={feedKind === option.value}
                                 className="feed-popup-item"
                                 onClick={() => selectFeedKind(option.value)}
                              >
                                 <span>{option.label}</span>
                                 {feedKind === option.value && <Icons name="check" size={15} aria-hidden="true" />}
                              </button>
                           ))}
                        </div>
                     )}
                  </div>
                  <div className="feed-toolbar-control feed-toolbar-topic">
                     <button
                        ref={topicTriggerRef}
                        type="button"
                        className={`feed-toolbar-trigger ${activeTopic !== TOPIC_ALL ? "is-active" : ""}`}
                        onClick={() => {
                           setIsFeedKindMenuOpen(false);
                           setIsAssessmentMenuOpen(false);
                           setIsSortMenuOpen(false);
                           setIsFilterMenuOpen(false);
                           setIsMobileControlsOpen(false);
                           setIsTopicMenuOpen((isOpen) => !isOpen);
                        }}
                        aria-haspopup="menu"
                        aria-expanded={isTopicMenuOpen}
                        aria-controls="community-topic-menu"
                     >
                        <span className="feed-control-trigger-label">{activeTopicLabel}</span>
                        <Icons name="chevron-down" size={15} aria-hidden="true" />
                     </button>

                     {isTopicMenuOpen && (
                        <div
                           ref={topicMenuRef}
                           id="community-topic-menu"
                           className="feed-popup-menu feed-toolbar-menu feed-topic-menu"
                           role="menu"
                           aria-label="Filter by topic"
                           onKeyDown={(event) => moveMenuFocus(event, closeTopicMenu)}
                        >
                           {TOPIC_FILTERS.map((topic) => (
                              <button
                                 key={topic.value}
                                 type="button"
                                 role="menuitemradio"
                                 aria-checked={activeTopic === topic.value}
                                 className="feed-popup-item"
                                 onClick={() => selectTopic(topic.value)}
                              >
                                 <span>{topic.label}</span>
                                 {activeTopic === topic.value && (
                                    <Icons name="check" size={15} aria-hidden="true" />
                                 )}
                              </button>
                           ))}
                        </div>
                     )}
                  </div>

                  <div className="feed-toolbar-control feed-toolbar-review">
                     <button
                        ref={assessmentTriggerRef}
                        type="button"
                        className={`feed-toolbar-trigger ${
                           activeAssessmentSource !== ASSESSMENT_SOURCES.ALL ? "is-active" : ""
                        }`}
                        onClick={() => {
                           setIsFeedKindMenuOpen(false);
                           setIsTopicMenuOpen(false);
                           setIsSortMenuOpen(false);
                           setIsFilterMenuOpen(false);
                           setIsMobileControlsOpen(false);
                           setIsAssessmentMenuOpen((isOpen) => !isOpen);
                        }}
                        aria-haspopup="menu"
                        aria-expanded={isAssessmentMenuOpen}
                        aria-controls="community-review-menu"
                     >
                        <span className="feed-control-trigger-label">{activeAssessmentLabel}</span>
                        <Icons name="chevron-down" size={15} aria-hidden="true" />
                     </button>

                     {isAssessmentMenuOpen && (
                        <div
                           ref={assessmentMenuRef}
                           id="community-review-menu"
                           className="feed-popup-menu feed-toolbar-menu"
                           role="menu"
                           aria-label="Filter by review source"
                           onKeyDown={(event) => moveMenuFocus(event, closeAssessmentMenu)}
                        >
                           {ASSESSMENT_FILTERS.map((source) => (
                              <button
                                 key={source.value}
                                 type="button"
                                 role="menuitemradio"
                                 aria-checked={activeAssessmentSource === source.value}
                                 className="feed-popup-item"
                                 onClick={() => selectAssessmentSource(source.value)}
                              >
                                 <span>{source.label}</span>
                                 {activeAssessmentSource === source.value && (
                                    <Icons name="check" size={15} aria-hidden="true" />
                                 )}
                              </button>
                           ))}
                        </div>
                     )}
                  </div>

                  <div className="feed-toolbar-control feed-toolbar-sort">
                     <button
                        ref={sortTriggerRef}
                        type="button"
                        className={`feed-toolbar-trigger ${sortOrder !== "newest" ? "is-active" : ""}`}
                        onClick={() => {
                           setIsFeedKindMenuOpen(false);
                           setIsTopicMenuOpen(false);
                           setIsAssessmentMenuOpen(false);
                           setIsFilterMenuOpen(false);
                           setIsMobileControlsOpen(false);
                           setIsSortMenuOpen((isOpen) => !isOpen);
                        }}
                        aria-haspopup="menu"
                        aria-expanded={isSortMenuOpen}
                        aria-controls="community-sort-menu"
                     >
                        <span className="feed-control-trigger-label">{activeSortLabel}</span>
                        <Icons name="chevron-down" size={15} aria-hidden="true" />
                     </button>

                     {isSortMenuOpen && (
                        <div
                           ref={sortMenuRef}
                           id="community-sort-menu"
                           className="feed-popup-menu feed-toolbar-menu"
                           role="menu"
                           aria-label="Sort Community content"
                           onKeyDown={(event) => moveMenuFocus(event, closeSortMenu)}
                        >
                           {SORT_OPTIONS.map((option) => (
                              <button
                                 key={option.value}
                                 type="button"
                                 role="menuitemradio"
                                 aria-checked={sortOrder === option.value}
                                 className="feed-popup-item"
                                 onClick={() => selectSortOrder(option.value)}
                              >
                                 <span>{option.label}</span>
                                 {sortOrder === option.value && <Icons name="check" size={15} aria-hidden="true" />}
                              </button>
                           ))}
                        </div>
                     )}
                  </div>

                  <div className="feed-toolbar-control feed-toolbar-filter">
                     <button
                        ref={filterTriggerRef}
                        type="button"
                        className={`feed-toolbar-trigger ${desktopFilterCount ? "is-active" : ""}`}
                        onClick={() => {
                           setIsFeedKindMenuOpen(false);
                           setIsTopicMenuOpen(false);
                           setIsAssessmentMenuOpen(false);
                           setIsSortMenuOpen(false);
                           setIsMobileControlsOpen(false);
                           setIsFilterMenuOpen((isOpen) => !isOpen);
                        }}
                        aria-haspopup="menu"
                        aria-expanded={isFilterMenuOpen}
                        aria-controls="community-filter-menu"
                     >
                        <Icons name="filter" size={15} aria-hidden="true" />
                        <span className="feed-control-trigger-label">Filters</span>
                        {desktopFilterCount > 0 && <span className="feed-filter-count">{desktopFilterCount}</span>}
                     </button>

                     {isFilterMenuOpen && (
                        <div
                           ref={filterMenuRef}
                           id="community-filter-menu"
                           className="feed-popup-menu feed-toolbar-menu feed-filter-menu"
                           role="menu"
                           aria-label="Content filters"
                           onKeyDown={(event) => moveMenuFocus(event, closeFilterMenu)}
                        >
                           <span className="feed-popup-section-label">Content format</span>
                           {CATEGORY_FILTERS.map((category) => (
                              <button
                                 key={category.value}
                                 type="button"
                                 role="menuitemradio"
                                 aria-checked={activeContentType === category.value}
                                 className="feed-popup-item"
                                 onClick={() => selectContentType(category.value)}
                              >
                                 <span className="feed-popup-item-label">
                                    {category.icon && <Icons name={category.icon} size={15} aria-hidden="true" />}
                                    {category.label}
                                 </span>
                                 {activeContentType === category.value && (
                                    <Icons name="check" size={15} aria-hidden="true" />
                                 )}
                              </button>
                           ))}
                           <div className="feed-popup-divider" role="separator" />
                           <button
                              type="button"
                              role="menuitem"
                              className="feed-popup-item feed-popup-action"
                              disabled={!hasActiveFilters}
                              onClick={() => {
                                 setActiveTopic(TOPIC_ALL);
                                 setActiveAssessmentSource(ASSESSMENT_SOURCES.ALL);
                                 setActiveContentType(CATEGORIES.ALL);
                                 closeFilterMenu();
                              }}
                           >
                              Clear filters
                           </button>
                        </div>
                     )}
                  </div>

                  <div className="feed-mobile-controls">
                     <button
                        ref={mobileControlsTriggerRef}
                        type="button"
                        className={`feed-toolbar-trigger ${mobileControlCount ? "is-active" : ""}`}
                        onClick={() => {
                           setIsFeedKindMenuOpen(false);
                           setIsTopicMenuOpen(false);
                           setIsAssessmentMenuOpen(false);
                           setIsSortMenuOpen(false);
                           setIsFilterMenuOpen(false);
                           setIsMobileControlsOpen((isOpen) => !isOpen);
                        }}
                        aria-haspopup="menu"
                        aria-expanded={isMobileControlsOpen}
                        aria-controls="community-mobile-controls-menu"
                     >
                        <Icons name="filter" size={15} aria-hidden="true" />
                        <span className="feed-control-trigger-label">Sort & Filter</span>
                        {mobileControlCount > 0 && <span className="feed-filter-count">{mobileControlCount}</span>}
                     </button>

                     {isMobileControlsOpen && (
                        <div
                           ref={mobileControlsMenuRef}
                           id="community-mobile-controls-menu"
                           className="feed-popup-menu feed-mobile-controls-menu"
                           role="menu"
                           aria-label="Sort and filter Community content"
                           onKeyDown={(event) => moveMenuFocus(event, closeMobileControls)}
                        >
                           <div className="feed-mobile-section partner-claim-filter">
                              <span className="feed-popup-section-label">Review</span>
                              {ASSESSMENT_FILTERS.map((source) => (
                                 <button
                                    key={source.value}
                                    type="button"
                                    role="menuitemradio"
                                    aria-checked={activeAssessmentSource === source.value}
                                    className="feed-popup-item"
                                    onClick={() => { setActiveAssessmentSource(source.value); if (source.value !== ASSESSMENT_SOURCES.ALL) setFeedKind("discussions"); }}
                                 >
                                    <span>{source.label}</span>
                                    {activeAssessmentSource === source.value && (
                                       <Icons name="check" size={15} aria-hidden="true" />
                                    )}
                                 </button>
                              ))}
                           </div>

                           <div className="feed-popup-divider" role="separator" />

                           <div className="feed-mobile-section">
                              <span className="feed-popup-section-label">Sort</span>
                              {SORT_OPTIONS.map((option) => (
                                 <button
                                    key={option.value}
                                    type="button"
                                    role="menuitemradio"
                                    aria-checked={sortOrder === option.value}
                                    className="feed-popup-item"
                                    onClick={() => setSortOrder(option.value)}
                                 >
                                    <span>{option.label}</span>
                                    {sortOrder === option.value && (
                                       <Icons name="check" size={15} aria-hidden="true" />
                                    )}
                                 </button>
                              ))}
                           </div>

                           <div className="feed-popup-divider" role="separator" />

                           <div className="feed-mobile-section partner-claim-filter">
                              <span className="feed-popup-section-label">Content format</span>
                              {CATEGORY_FILTERS.map((category) => (
                                 <button
                                    key={category.value}
                                    type="button"
                                    role="menuitemradio"
                                    aria-checked={activeContentType === category.value}
                                    className="feed-popup-item"
                                    onClick={() => { setActiveContentType(category.value); if (category.value !== CATEGORIES.ALL) setFeedKind("discussions"); }}
                                 >
                                    <span className="feed-popup-item-label">
                                       {category.icon && <Icons name={category.icon} size={15} aria-hidden="true" />}
                                       {category.label}
                                    </span>
                                    {activeContentType === category.value && (
                                       <Icons name="check" size={15} aria-hidden="true" />
                                    )}
                                 </button>
                              ))}
                           </div>

                           <div className="feed-popup-divider" role="separator" />

                           <div className="feed-mobile-actions">
                              <button
                                 type="button"
                                 role="menuitem"
                                 className="feed-popup-item feed-popup-action"
                                 disabled={mobileControlCount === 0}
                                 onClick={() => {
                                    setFeedKind("all");
                                     setActiveAssessmentSource(ASSESSMENT_SOURCES.ALL);
                                    setSortOrder("newest");
                                    setActiveContentType(CATEGORIES.ALL);
                                 }}
                              >
                                 Reset
                              </button>
                              <button
                                 type="button"
                                 role="menuitem"
                                 className="feed-popup-item feed-popup-action feed-popup-action--primary"
                                 onClick={closeMobileControls}
                              >
                                 Done
                              </button>
                           </div>
                        </div>
                     )}
                  </div>
               </div>
            </section>

            {activeSearchTerm && <p className="feed-search-summary">Results for “{activeSearchTerm}”</p>}
            <div className="feed-results-status" role="status" aria-live="polite" aria-atomic="true">
               {loading && threads.length === 0 ? "Loading Community feed." : ""}
            </div>
            {threads.length === 0 && loading && <FeedSkeleton />}
            {loadError && (
               <div className="feed-load-error" role="alert">
                  <span>{loadError}</span>
                  <button
                     type="button"
                     className="feed-retry-btn"
                     onClick={() => fetchThreadsPage(retryUrl, requestGenerationRef.current)}
                     disabled={loading}
                  >
                     Try again
                  </button>
               </div>
            )}

            {threads.length === 0 && !loading && !loadError && (
               <section className="feed-empty" aria-labelledby="feed-empty-title">
                  <Icons name="message-square" size={24} aria-hidden="true" />
                  <h2 id="feed-empty-title">
                     {feedKind === "partner_posts"
                         ? "No matching partner posts yet."
                         : feedKind === "all"
                           ? "No matching Community content yet."
                           : activeSearchTerm
                             ? `No discussions found for “${activeSearchTerm}”.`
                             : activeTopic !== TOPIC_ALL ||
                                 activeAssessmentSource !== ASSESSMENT_SOURCES.ALL ||
                                 activeContentType !== CATEGORIES.ALL
                               ? "No discussions match these filters."
                               : "No community discussions yet."}
                  </h2>
                  <p>Try another filter or return later as new content is added.</p>
               </section>
            )}

            {threads.length > 0 && (
               <div className="feed-posts" aria-label="Community feed">
                  {threads.map((thread) => {
                     if (thread.item_type === "ORGANIZATION_POST") return <PartnerPostCard key={feedItemKey(thread)} post={thread} isCommunity onDeleted={()=>setPublicationRefresh(v=>v+1)} />;
                     const claimText = thread.claim?.context_text?.trim() || "";
                     const captionText = thread.caption?.trim() || "";
                     const isEditing = editingThreadId === thread.id;
                     const contextsMatch = Boolean(claimText) && normalizeComparableText(claimText) === normalizeComparableText(captionText);
                     const showCommunityContext =
                        isEditing || (Boolean(captionText) && (!claimText || !contextsMatch));
                     const contextLabel = claimText ? "Community context" : "Discussion";
                     const detailPath = `/thread/detail/${thread.id}`;
                     const menuIsOpen = openMenuThreadId === thread.id;

                     return (
                        <article key={feedItemKey(thread)} className="feed-card" aria-label={`Discussion by ${thread.author.username}`}>
                           <header className="feed-card-header">
                              <div className="feed-author-identity">
                                 <Link className="feed-author-link" to={`/user/${thread.author.username}`}>
                                    <span className="feed-author-avatar" aria-hidden={!thread.author.avatar_url}>
                                       {thread.author.avatar_url ? (
                                          <img src={thread.author.avatar_url} alt={`${thread.author.username}'s avatar`} loading="lazy" />
                                       ) : (
                                          <Icons name="user" size={19} aria-hidden="true" />
                                       )}
                                    </span>
                                    <span className="feed-author-meta">
                                       <span className="feed-author-name">@{thread.author.username}</span>
                                       <time className="feed-author-time" dateTime={thread.created_at}>{timeAgo(thread.created_at)}</time>
                                    </span>
                                 </Link>
                                 <PartnerAffiliations affiliations={thread.author.partner_affiliations} compact />
                              </div>

                              <div className="feed-thread-menu-wrap">
                                 <button
                                    ref={(node) => {
                                       if (node) threadMenuRefs.current.set(thread.id, node);
                                       else threadMenuRefs.current.delete(thread.id);
                                    }}
                                    type="button"
                                    className="feed-more-btn"
                                    onClick={(event) => {
                                       event.stopPropagation();
                                       setOpenMenuThreadId((currentId) => (currentId === thread.id ? null : thread.id));
                                    }}
                                    aria-label={`More actions for discussion by ${thread.author.username}`}
                                    aria-haspopup="menu"
                                    aria-expanded={menuIsOpen}
                                    aria-controls={`thread-actions-${thread.id}`}
                                 >
                                    <Icons name="more-horizontal" size={20} aria-hidden="true" />
                                 </button>

                                 {menuIsOpen && (
                                    <div
                                       id={`thread-actions-${thread.id}`}
                                       className={`feed-popup-menu feed-thread-menu ${isPlatformStaff ? "feed-thread-menu--staff" : ""}`}
                                       role="menu"
                                       aria-label={`Discussion actions for ${thread.author.username}`}
                                       onKeyDown={(event) => moveMenuFocus(event, closeThreadMenu)}
                                    >
                                       {!canParticipateInCommunity ? (
                                          <>
                                             {isPlatformStaff && (
                                                <button
                                                   type="button"
                                                   role="menuitem"
                                                   className="feed-popup-item feed-popup-item--staff-flag"
                                                   onClick={(event) => openStaffFlagDialog(event, thread)}
                                                   disabled={reportingThreadId === thread.id}
                                                >
                                                   <Icons name="flag" size={16} aria-hidden="true" />
                                                   {reportingThreadId === thread.id ? "Flagging..." : "Flag for Safety Review"}
                                                </button>
                                             )}
                                             <button type="button" role="menuitem" className="feed-popup-item" onClick={(event) => shareThread(event, thread)} disabled={sharingThreadId === thread.id}>
                                                <Icons name="share-2" size={16} aria-hidden="true" /> {sharingThreadId === thread.id ? "Sharing..." : "Share"}
                                             </button>
                                          </>
                                       ) : isThreadOwner(thread) ? (
                                          <>
                                             {canContribute && (
                                                <button type="button" role="menuitem" className="feed-popup-item" onClick={(event) => startEditThread(event, thread)}>
                                                   <Icons name="pencil" size={16} aria-hidden="true" /> Edit
                                                </button>
                                             )}
                                             <button type="button" role="menuitem" className="feed-popup-item" onClick={(event) => shareThread(event, thread)} disabled={sharingThreadId === thread.id}>
                                                <Icons name="share-2" size={16} aria-hidden="true" /> {sharingThreadId === thread.id ? "Sharing..." : "Share"}
                                             </button>
                                             <button type="button" role="menuitem" className="feed-popup-item feed-popup-item--danger" onClick={(event) => openDeleteDialog(event, thread)} disabled={deletingThreadId === thread.id}>
                                                <Icons name="trash" size={16} aria-hidden="true" /> Delete
                                             </button>
                                          </>
                                       ) : (
                                          <>
                                             <button type="button" role="menuitem" className="feed-popup-item" onClick={(event) => openReportDialog(event, thread)} disabled={reportingThreadId === thread.id}>
                                                <Icons name="flag" size={16} aria-hidden="true" /> Report
                                             </button>
                                             <button type="button" role="menuitem" className="feed-popup-item" onClick={(event) => shareThread(event, thread)} disabled={sharingThreadId === thread.id}>
                                                <Icons name="share-2" size={16} aria-hidden="true" /> {sharingThreadId === thread.id ? "Sharing..." : "Share"}
                                             </button>
                                          </>
                                       )}
                                    </div>
                                 )}
                              </div>
                           </header>

                           <div className="feed-card-body">
                              {claimText && (
                                 <section className="feed-text-block">
                                    <h2 className="feed-content-label">Claim</h2>
                                    <Link className="feed-claim-link" to={detailPath}>{claimText}</Link>
                                 </section>
                              )}

                              {showCommunityContext && (
                                 <section className="feed-text-block feed-text-block--context">
                                    <h2 className="feed-content-label">{contextLabel}</h2>
                                    {isEditing ? (
                                       <div className="feed-edit-wrap">
                                          <RichTextEditor
                                             value={editingCaptionRich}
                                             fallbackText={editingCaption}
                                             profile="discussion"
                                             onChange={(richValue, plainText) => {
                                                setEditingCaptionRich(richValue);
                                                setEditingCaption(plainText);
                                             }}
                                             ariaLabel="Edit community context"
                                             placeholder="Update community context..."
                                          />
                                          <div className="feed-edit-actions">
                                             <button type="button" className="feed-action-btn feed-action-btn--primary" onClick={(event) => saveEditThread(event, thread.id)} disabled={savingThreadId === thread.id}>
                                                {savingThreadId === thread.id ? "Saving..." : "Save"}
                                             </button>
                                             <button type="button" className="feed-action-btn" onClick={cancelEditThread} disabled={savingThreadId === thread.id}>Cancel</button>
                                          </div>
                                       </div>
                                    ) : (
                                       <div className="feed-context-rich">
                                          <RichTextRenderer
                                             value={thread.caption_rich}
                                             fallbackText={captionText}
                                             profile="discussion"
                                          />
                                       </div>
                                    )}
                                 </section>
                              )}

                              <MediaPreview thread={thread} claimText={claimText} failed={failedMediaIds.has(thread.id)} onError={() => markMediaFailed(thread.id)} />

                              <AssessmentSummary claim={thread.claim} />
                           </div>

                           <footer className="feed-card-actions" aria-label="Community activity">
                              <button type="button" className="feed-card-action" onClick={() => handleThreadClick(thread.id, "comments")}>
                                 <Icons name="message-square" size={18} aria-hidden="true" />
                                 <span>Comment</span>
                                 <span className="feed-count" aria-label={`${thread.comment_count} comments`}>{thread.comment_count}</span>
                              </button>
                              <button
                                 type="button"
                                 className="feed-card-action feed-card-action--primary"
                                 onClick={() => handleThreadClick(thread.id, "evidence", { openEvidenceForm: true })}
                                 disabled={canParticipateInCommunity && !canContribute}
                                 title={
                                    canParticipateInCommunity && !canContribute
                                       ? restrictionSummary
                                       : undefined
                                 }
                              >
                                 <Icons name="circle-plus" size={18} aria-hidden="true" /> <span>Add Evidence</span>
                              </button>
                              <button type="button" className="feed-card-action" onClick={() => handleThreadClick(thread.id, "evidence")}>
                                 <Icons name="paperclip" size={18} aria-hidden="true" />
                                 <span className="feed-evidence-label-desktop">Evidence submissions</span>
                                 <span className="feed-evidence-label-mobile">Evidence</span>
                                 <span className="feed-count" aria-label={`${thread.evidence_count} evidence submissions`}>{thread.evidence_count}</span>
                              </button>
                           </footer>
                        </article>
                     );
                  })}

                  {hasMore && currentCursor && (
                     <div className="feed-pagination">
                        <button type="button" className="feed-load-more" onClick={() => fetchThreadsPage(currentCursor, requestGenerationRef.current)} disabled={loading}>
                           {loading ? "Loading more..." : "Load more"}
                        </button>
                        <div className="feed-pagination-status" role="status" aria-live="polite">
                           {loading ? "Loading more discussions." : "More discussions are available."}
                        </div>
                        <div ref={observerTarget} className="feed-load-sentinel" aria-hidden="true" />
                     </div>
                  )}
                  {!hasMore && <p className="feed-end-message" role="status">You’ve reached the end of the community feed.</p>}
               </div>
            )}

            {deleteDialog.open && (
               <div className="feed-modal-overlay" onMouseDown={(event) => event.target === event.currentTarget && closeDeleteDialog()}>
                  <div ref={dialogRef} className="feed-modal" role="dialog" aria-modal="true" aria-labelledby="delete-dialog-title" aria-describedby="delete-dialog-description" tabIndex="-1">
                     <h2 id="delete-dialog-title" className="feed-modal-title">Delete discussion?</h2>
                     <p id="delete-dialog-description" className="feed-modal-text">This removes the community discussion. The action cannot be undone.</p>
                     <div className="feed-modal-actions">
                        <button ref={deleteCancelRef} type="button" className="feed-modal-btn" onClick={closeDeleteDialog} disabled={Boolean(deletingThreadId)}>Cancel</button>
                        <button type="button" className="feed-modal-btn feed-modal-btn--danger" onClick={confirmDeleteThread} disabled={Boolean(deletingThreadId)}>
                           {deletingThreadId ? "Deleting..." : "Delete discussion"}
                        </button>
                     </div>
                  </div>
               </div>
            )}

            {reportDialog.open && (
               <CommunityReportDialog
                  open
                  busy={Boolean(reportingThreadId)}
                  targetLabel="discussion"
                  variant={reportDialog.mode === "staff-flag" ? "staff-flag" : "report"}
                  onClose={closeReportDialog}
                  onSubmit={submitReportThread}
                  fallbackFocusRef={mainRef}
                  returnFocusRef={dialogReturnFocusRef}
               />
            )}
         </main>
      </div>
   );
}

export default CommunityFeed;
