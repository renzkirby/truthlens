import { useCallback, useEffect, useMemo, useState } from "react";

import { useAuth } from "../../hooks/useAuth";
import { useNotification } from "../../hooks/useNotification";
import { resolveApiEndpoint } from "../../utils/api";
import { userFacingErrorMessage } from "../../utils/userFacingError";
import Icons from "../Icons.jsx";
import Button from "../ui/Button.jsx";
import Select from "../ui/Select.jsx";
import Textarea from "../ui/Textarea.jsx";

const ACTION_LABELS = {
   WARNING: "Warning",
   TEMPORARY_RESTRICTION: "Temporary restriction",
   INDEFINITE_RESTRICTION: "Restriction with no end date",
};

const STATE_LABELS = {
   ACTIVE: "Active",
   EXPIRED: "Expired",
   REVOKED: "No longer active",
   WARNING: "Issued",
};

function formatDateTime(value) {
   if (!value) return "";
   const date = new Date(value);
   if (Number.isNaN(date.getTime())) return "";
   return new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
   }).format(date);
}

function accountActionError(error, fallback) {
   return userFacingErrorMessage(error, {
      fallback,
      authMessage: "Your session expired. Sign in again to continue Platform Safety review.",
      permissionMessage: "Your account does not have permission to manage Community account actions.",
      conflictMessage: "This account action changed before your request completed. Refresh and review the latest state.",
      serviceMessage: "Warnings and restrictions are temporarily unavailable. Try again shortly.",
   });
}

export function SafetyAccountActionForm({
   detail,
   safetyFetch,
   onUpdated,
   onBusyChange,
   onDraftChange,
}) {
   const { addToast } = useNotification();
   const [action, setAction] = useState("");
   const [durationCode, setDurationCode] = useState("24_HOURS");
   const [userRationale, setUserRationale] = useState("");
   const [internalNote, setInternalNote] = useState("");
   const [confirmIndefinite, setConfirmIndefinite] = useState(false);
   const [submitting, setSubmitting] = useState(false);
   const [error, setError] = useState("");

   const decision = detail?.safety_decision;
   const enforcement = detail?.account_enforcement;
   const reconsiderationPending =
      Boolean(detail?.reconsideration) && !detail?.reconsideration?.outcome;
   const reversedContent = detail?.reconsideration?.outcome === "REVERSED";
   const eligible =
      decision?.action === "REMOVE" &&
      !reversedContent;

   useEffect(() => {
      setAction("");
      setDurationCode("24_HOURS");
      setUserRationale("");
      setInternalNote("");
      setConfirmIndefinite(false);
      setError("");
   }, [detail?.id, enforcement?.id]);

   if (!eligible) return null;

   if (enforcement) {
      return (
         <section className="safety-account-action-card">
            <div className="safety-subheading-row">
               <div>
                  <h4>Account action</h4>
                  <p>Warnings and restrictions are separate from the decision to remove content.</p>
               </div>
               <span className="safety-account-action-status">
                  {STATE_LABELS[enforcement.state] || enforcement.state}
               </span>
            </div>

            <dl className="safety-thread-provenance">
               <div>
                  <dt>Action</dt>
                  <dd>{ACTION_LABELS[enforcement.action] || enforcement.action}</dd>
               </div>
               <div>
                  <dt>Affected account</dt>
                  <dd>{enforcement.user?.username ? `@${enforcement.user.username}` : "Account unavailable"}</dd>
               </div>
               <div>
                  <dt>Rule violated</dt>
                  <dd>{enforcement.violation?.title || decision.violation_title}</dd>
               </div>
               {enforcement.restriction_ends_at ? (
                  <div>
                     <dt>Restriction ends</dt>
                     <dd>{formatDateTime(enforcement.restriction_ends_at)}</dd>
                  </div>
               ) : null}
            </dl>

            <div className="safety-account-action-reason">
               <strong>Reason shown to the user</strong>
               <p>{enforcement.user_rationale}</p>
            </div>
         </section>
      );
   }

   if (detail?.account_enforcement_available === false) {
      return (
         <section className="safety-account-action-card is-disabled">
            <div className="safety-subheading-row">
               <div>
                  <h4>Account action</h4>
                  <p>Warnings and restrictions are separate from the decision to remove content.</p>
               </div>
            </div>
            <div className="safety-account-action-disabled">
               <Icons name="info" size={16} />
               <span>
                  {reconsiderationPending
                     ? "Complete the content removal review before deciding on a warning or restriction."
                     : "This historical removal predates the Community account-enforcement policy and cannot be used to issue a new warning or restriction."}
               </span>
            </div>
         </section>
      );
   }

   const submit = async (event) => {
      event.preventDefault();
      if (!action) {
         setError("Choose an account action or leave this content removal without one.");
         return;
      }
      if (userRationale.trim().length < 20) {
         setError("Write a clear user-facing reason of at least 20 characters.");
         return;
      }
      if (action === "INDEFINITE_RESTRICTION" && !confirmIndefinite) {
         setError("Confirm that the indefinite restriction has no automatic end date.");
         return;
      }

      setSubmitting(true);
      onBusyChange?.(true);
      setError("");

      try {
         const body = {
            action,
            user_rationale: userRationale.trim(),
            internal_note: internalNote.trim(),
         };
         if (action === "TEMPORARY_RESTRICTION") {
            body.duration_code = durationCode;
         }
         if (action === "INDEFINITE_RESTRICTION") {
            body.confirm_indefinite = true;
         }

         const updated = await safetyFetch(
            resolveApiEndpoint("SAFETY_ACCOUNT_ENFORCEMENT", detail.id),
            { method: "POST", body },
         );

         onUpdated?.(updated);
         addToast({
            type: "success",
            message:
               action === "WARNING"
                  ? "Community warning recorded."
                  : "Community contribution restriction issued.",
         });
      } catch (requestError) {
         setError(
            accountActionError(
               requestError,
               "We couldn't record this Community account action. Review the fields and try again.",
            ),
         );
      } finally {
         setSubmitting(false);
         onBusyChange?.(false);
      }
   };

   return (
      <section className="safety-account-action-card">
         <div className="safety-subheading-row">
            <div>
               <h4>Account action</h4>
               <p>
                  Optional. A content removal does not automatically require an account action.
               </p>
            </div>
         </div>

         <form className="safety-account-action-form" onSubmit={submit} onChangeCapture={() => onDraftChange?.(true)}>
            <label>
               <span>Account action</span>
               <Select
                  density="standard"
                  value={action}
                  disabled={submitting}
                  onChange={(event) => {
                     setAction(event.target.value);
                     setConfirmIndefinite(false);
                     setError("");
                  }}
               >
                  <option value="">No account action</option>
                  <option value="WARNING">Warning</option>
                  <option value="TEMPORARY_RESTRICTION">Temporary restriction</option>
                  <option value="INDEFINITE_RESTRICTION">Restriction with no end date</option>
               </Select>
            </label>

            {action === "TEMPORARY_RESTRICTION" ? (
               <label>
                  <span>Duration</span>
                  <Select
                     density="standard"
                     value={durationCode}
                     disabled={submitting}
                     onChange={(event) => setDurationCode(event.target.value)}
                  >
                     <option value="24_HOURS">24 hours</option>
                     <option value="7_DAYS">7 days</option>
                     <option value="30_DAYS">30 days</option>
                  </Select>
               </label>
            ) : null}

            {action ? (
               <>
                  <label>
                     <span>Reason shown to the user *</span>
                     <small>
                        Explain why this warning or restriction is appropriate for the violation. Do not include
                        reporter identity or private information.
                     </small>
                     <Textarea
                        density="standard"
                        rows={4}
                        maxLength={3000}
                        value={userRationale}
                        disabled={submitting}
                        onChange={(event) => setUserRationale(event.target.value)}
                     />
                  </label>

                  <label>
                     <span>Private reviewer note</span>
                     <small>Visible only to Platform Safety.</small>
                     <Textarea
                        density="standard"
                        rows={3}
                        maxLength={5000}
                        value={internalNote}
                        disabled={submitting}
                        onChange={(event) => setInternalNote(event.target.value)}
                     />
                  </label>
               </>
            ) : null}

            {action === "INDEFINITE_RESTRICTION" ? (
               <label className="safety-account-confirmation">
                  <input
                     type="checkbox"
                     checked={confirmIndefinite}
                     disabled={submitting}
                     onChange={(event) => setConfirmIndefinite(event.target.checked)}
                  />
                  <span>
                     I understand that this Community restriction has no automatic
                     end date. Verification, reading, reporting, and separately
                     authorized Partner Workspace access remain available.
                  </span>
               </label>
            ) : null}

            {error ? (
               <p className="safety-account-form-error" role="alert">{error}</p>
            ) : null}

            {action ? (
               <div className="safety-decision-controls">
                  <Button
                     type="button"
                     variant="secondary"
                     density="standard"
                     disabled={submitting}
                     onClick={() => {
                        setAction("");
                        setUserRationale("");
                        setInternalNote("");
                        setConfirmIndefinite(false);
                        setError("");
                        onDraftChange?.(false);
                     }}
                  >
                     No account action
                  </Button>
                  <Button
                     type="submit"
                     variant={action === "INDEFINITE_RESTRICTION" ? "destructive" : "primary"}
                     density="comfortable"
                     disabled={submitting}
                     loading={submitting}
                     loadingLabel="Recording…"
                  >
                     {action === "WARNING" ? "Issue warning" : "Issue restriction"}
                  </Button>
               </div>
            ) : (
               <p className="safety-policy-helper">
                  No warning or restriction is the default. Issue one only when
                  the confirmed violation and context justify a separate consequence.
               </p>
            )}
         </form>
      </section>
   );
}

function ReviewStartForm({ enforcement, onStart, busy }) {
   const requirement = enforcement.review_internal?.independence_requirement;
   const [independenceNote, setIndependenceNote] = useState("");
   const [overrideRationale, setOverrideRationale] = useState("");

   return (
      <form
         className="safety-access-inline-form"
         onSubmit={(event) => {
            event.preventDefault();
            onStart({
               reviewer_independence_note: independenceNote.trim(),
               independence_override_rationale: overrideRationale.trim(),
            });
         }}
      >
         {requirement === "OVERRIDE_RATIONALE" ? (
            <label>
               <span>Reason for reviewing your own decision *</span>
               <Textarea
                  density="standard"
                  rows={3}
                  value={overrideRationale}
                  disabled={busy}
                  onChange={(event) => setOverrideRationale(event.target.value)}
               />
               <small>
                  Another qualified Safety reviewer is available. Explain why you are
                  reviewing your own original account action.
               </small>
            </label>
         ) : requirement === "UNAVAILABLE_NOTE" ? (
            <label>
               <span>Why independent review is unavailable *</span>
               <Textarea
                  density="standard"
                  rows={3}
                  value={independenceNote}
                  disabled={busy}
                  onChange={(event) => setIndependenceNote(event.target.value)}
               />
               <small>Record why independent review is not available.</small>
            </label>
         ) : (
            <p className="safety-policy-helper">
               You did not issue the original account action, so this review is independent.
            </p>
         )}

         <Button type="submit" variant="primary" density="standard" disabled={busy}>
            Start review
         </Button>
      </form>
   );
}

function ReviewResolveForm({ onResolve, busy }) {
   const [outcome, setOutcome] = useState("UPHELD");
   const [rationale, setRationale] = useState("");
   const [internalNote, setInternalNote] = useState("");

   return (
      <form
         className="safety-access-inline-form"
         onSubmit={(event) => {
            event.preventDefault();
            onResolve({
               outcome,
               resolution_rationale: rationale.trim(),
               internal_note: internalNote.trim(),
            });
         }}
      >
         <label>
            <span>Review outcome</span>
            <Select
               density="standard"
               value={outcome}
               disabled={busy}
               onChange={(event) => setOutcome(event.target.value)}
            >
               <option value="UPHELD">Keep warning or restriction</option>
               <option value="REVERSED">Withdraw warning or restriction</option>
            </Select>
         </label>
         <label>
            <span>Explanation shown to the user *</span>
            <Textarea
               density="standard"
               rows={3}
               value={rationale}
               disabled={busy}
               maxLength={3000}
               onChange={(event) => setRationale(event.target.value)}
            />
         </label>
         <label>
            <span>Private reviewer note</span>
            <Textarea
               density="standard"
               rows={2}
               value={internalNote}
               disabled={busy}
               maxLength={5000}
               onChange={(event) => setInternalNote(event.target.value)}
            />
         </label>
         <Button
            type="submit"
            variant={outcome === "REVERSED" ? "primary" : "secondary"}
            density="standard"
            disabled={busy || rationale.trim().length < 20}
         >
            Resolve review
         </Button>
      </form>
   );
}

function LiftForm({ onLift, busy }) {
   const [rationale, setRationale] = useState("");

   return (
      <form
         className="safety-access-inline-form"
         onSubmit={(event) => {
            event.preventDefault();
            onLift(rationale.trim());
         }}
      >
         <label>
            <span>Why should this restriction end early? *</span>
            <Textarea
               density="standard"
               rows={3}
               value={rationale}
               disabled={busy}
               maxLength={3000}
               onChange={(event) => setRationale(event.target.value)}
            />
         </label>
         <Button
            type="submit"
            variant="secondary"
            density="standard"
            disabled={busy || rationale.trim().length < 20}
         >
            Lift restriction early
         </Button>
      </form>
   );
}

export default function CommunityAccountEnforcementPanel({ safetyFetch, canLeaveReview, onDraftChange, onBusyChange }) {
   const { user } = useAuth();
   const { addToast } = useNotification();
   const [filter, setFilter] = useState("PENDING_REVIEW");
   const [data, setData] = useState({ count: 0, results: [] });
   const [loading, setLoading] = useState(true);
   const [error, setError] = useState("");
   const [busyId, setBusyId] = useState(null);
   const [expandedId, setExpandedId] = useState(null);
   const [refreshVersion, setRefreshVersion] = useState(0);

   const endpoint = useMemo(() => {
      const query = new URLSearchParams();
      if (filter) query.set("status", filter);
      query.set("limit", "50");
      const base = resolveApiEndpoint("SAFETY_ACCOUNT_ENFORCEMENTS");
      return `${base}?${query.toString()}`;
   }, [filter]);

   const reload = useCallback(() => {
      setRefreshVersion((value) => value + 1);
   }, []);

   useEffect(() => {
      let cancelled = false;
      setLoading(true);
      setError("");

      safetyFetch(endpoint, { method: "GET" })
         .then((response) => {
            if (cancelled) return;
            setData({
               count: Number(response?.count || 0),
               results: Array.isArray(response?.results) ? response.results : [],
            });
         })
         .catch((requestError) => {
            if (!cancelled) {
               setData({ count: 0, results: [] });
               setError(
                  accountActionError(
                     requestError,
                     "We couldn't load Community account actions. Try again.",
                  ),
               );
            }
         })
         .finally(() => {
            if (!cancelled) setLoading(false);
         });

      return () => {
         cancelled = true;
      };
   }, [endpoint, refreshVersion, safetyFetch]);

   const mutate = async (enforcement, endpointKey, endpointId, body, successMessage) => {
      if (busyId) return;
      setBusyId(enforcement.id);
      onBusyChange(true);
      setError("");
      try {
         await safetyFetch(resolveApiEndpoint(endpointKey, endpointId), {
            method: "POST",
            body,
         });
         addToast({ type: "success", message: successMessage });
         onDraftChange(false);
         setExpandedId(null);
         reload();
      } catch (requestError) {
         setError(
            accountActionError(
               requestError,
               "We couldn't update this Community account action. Review the fields and try again.",
            ),
         );
      } finally {
         setBusyId(null);
         onBusyChange(false);
      }
   };

   return (
      <section className="safety-access-panel safety-access-standalone" aria-label="Account Enforcement">
            <div className="safety-access-panel-body" onChangeCapture={(event) => {
               if (event.target.closest("form")) onDraftChange(true);
            }}>
               <div className="safety-access-controls">
                  <label>
                     <span>Show</span>
                     <Select
                        density="standard"
                        value={filter}
                        disabled={loading || Boolean(busyId)}
                        onChange={(event) => {
                           if (!canLeaveReview()) return;
                           onDraftChange(false);
                           setExpandedId(null);
                           setLoading(true);
                           setData({ count: 0, results: [] });
                           setFilter(event.target.value);
                        }}
                     >
                        <option value="PENDING_REVIEW">Pending review requests</option>
                        <option value="ACTIVE">Active restrictions</option>
                        <option value="">Recent account actions</option>
                        <option value="WARNING">Warnings</option>
                     </Select>
                  </label>
                  <Button
                     type="button"
                     variant="secondary"
                     density="standard"
                     disabled={loading || Boolean(busyId)}
                     onClick={() => {
                        if (!canLeaveReview()) return;
                        onDraftChange(false);
                        setExpandedId(null);
                        reload();
                     }}
                  >
                     Refresh
                  </Button>
               </div>

               {error ? <p className="safety-account-form-error" role="alert">{error}</p> : null}
               {!loading && !error && data.results.length === 50 && <p className="safety-policy-helper">Showing up to 50 recent matching records. More records may exist.</p>}

               {loading ? (
                  <div className="safety-state" role="status">
                     <Icons name="loader" size={18} className="safety-spinner" />
                     <span>Loading Community account actions…</span>
                  </div>
               ) : error && data.results.length === 0 ? null : data.results.length === 0 ? (
                  <div className="safety-inline-empty">{filter === "PENDING_REVIEW" ? "No account actions are awaiting or undergoing review. You can still view active restrictions or recent account actions." : "No account actions match this view."}</div>
               ) : (
                  <div className="safety-access-list">
                     {data.results.map((enforcement) => {
                        const expanded = expandedId === enforcement.id;
                        const busy = busyId === enforcement.id;
                        const review = enforcement.review;
                        const reviewInternal = enforcement.review_internal;
                        const currentReviewer =
                           reviewInternal?.reviewer &&
                           String(reviewInternal.reviewer.id) === String(user?.id);
                        const canLift =
                           enforcement.state === "ACTIVE" &&
                           enforcement.action !== "WARNING";

                        return (
                           <article key={enforcement.id} className="safety-access-item">
                              <button
                                 type="button"
                                 className="safety-access-item-summary"
                                 disabled={Boolean(busyId)}
                                 onClick={() => {
                                    if (!canLeaveReview()) return;
                                    onDraftChange(false);
                                    setExpandedId(expanded ? null : enforcement.id);
                                 }}
                                 aria-expanded={expanded}
                              >
                                 <span>
                                    <strong>
                                       {enforcement.user?.username
                                          ? `@${enforcement.user.username}`
                                          : enforcement.user?.username_snapshot || "Account unavailable"}
                                    </strong>
                                    <small>{ACTION_LABELS[enforcement.action] || "Account action"}</small>
                                    {enforcement.violation?.title && <small>{enforcement.violation.title}</small>}
                                    {enforcement.state === "ACTIVE" && enforcement.restriction_ends_at && <small>Ends {formatDateTime(enforcement.restriction_ends_at)}</small>}
                                    {review?.status === "SUBMITTED" && <small className="safety-account-review-status">Review requested</small>}
                                    {review?.status === "UNDER_REVIEW" && <small className="safety-account-review-status">Under review</small>}
                                 </span>
                                 <span>
                                    <small>{STATE_LABELS[enforcement.state] || enforcement.state}</small>
                                    <Icons name={expanded ? "chevron-up" : "chevron-down"} size={15} />
                                 </span>
                              </button>

                              {expanded ? (
                                 <div className="safety-access-item-detail">
                                    <dl className="safety-thread-provenance">
                                       <div>
                                          <dt>Rule violated</dt>
                                          <dd>{enforcement.violation?.title || "Community Guidelines"}</dd>
                                       </div>
                                       <div>
                                          <dt>Issued</dt>
                                          <dd>{formatDateTime(enforcement.issued_at)}</dd>
                                       </div>
                                       <div>
                                          <dt>Issued by</dt>
                                          <dd>{enforcement.issued_by?.username ? `@${enforcement.issued_by.username}` : "Reviewer unavailable"}</dd>
                                       </div>
                                       {enforcement.restriction_ends_at ? (
                                          <div>
                                             <dt>Ends</dt>
                                             <dd>{formatDateTime(enforcement.restriction_ends_at)}</dd>
                                          </div>
                                       ) : null}
                                    </dl>

                                    <div className="safety-account-action-reason">
                                       <strong>Reason shown to the user</strong>
                                       <p>{enforcement.user_rationale}</p>
                                    </div>

                                    {enforcement.internal_note ? (
                                       <div className="safety-account-internal-note">
                                          <strong>Private reviewer note</strong>
                                          <p>{enforcement.internal_note}</p>
                                       </div>
                                    ) : null}

                                    {review?.status === "SUBMITTED" ? (
                                       <div className="safety-access-review-block">
                                          <h5>Review requested</h5>
                                          <blockquote>{review.request_statement}</blockquote>
                                          <ReviewStartForm
                                             enforcement={enforcement}
                                             busy={busy}
                                             onStart={(body) =>
                                                mutate(
                                                   enforcement,
                                                   "SAFETY_ACCOUNT_ENFORCEMENT_REVIEW_START",
                                                   review.id,
                                                   body,
                                                   "Account action review started.",
                                                )
                                             }
                                          />
                                       </div>
                                    ) : review?.status === "UNDER_REVIEW" ? (
                                       <div className="safety-access-review-block">
                                          <h5>Under review</h5>
                                          <blockquote>{review.request_statement}</blockquote>
                                          {currentReviewer ? (
                                             <ReviewResolveForm
                                                busy={busy}
                                                onResolve={(body) =>
                                                   mutate(
                                                      enforcement,
                                                      "SAFETY_ACCOUNT_ENFORCEMENT_REVIEW_RESOLVE",
                                                      review.id,
                                                      body,
                                                      "Account action review resolved.",
                                                   )
                                                }
                                             />
                                          ) : (
                                             <p className="safety-policy-helper">
                                                Assigned to {reviewInternal?.reviewer?.username ? `@${reviewInternal.reviewer.username}` : "another Safety reviewer"}.
                                             </p>
                                          )}
                                       </div>
                                    ) : review ? (
                                       <div className="safety-access-review-block">
                                          <h5>Account action review</h5>
                                          <p>
                                             {review.status === "MOOT"
                                                ? "Review closed because the original content removal was overturned."
                                                : review.outcome === "REVERSED"
                                                  ? "The warning or restriction was overturned."
                                                  : "The warning or restriction was kept."}
                                          </p>
                                          {review.resolution_rationale ? <p>{review.resolution_rationale}</p> : null}
                                       </div>
                                    ) : null}

                                    {canLift ? (
                                       <details className="safety-access-lift">
                                          <summary>Lift restriction early</summary>
                                          <LiftForm
                                             busy={busy}
                                             onLift={(rationale) =>
                                                mutate(
                                                   enforcement,
                                                   "SAFETY_ACCOUNT_ENFORCEMENT_LIFT",
                                                   enforcement.id,
                                                   { rationale },
                                                   "Community restriction lifted.",
                                                )
                                             }
                                          />
                                       </details>
                                    ) : null}
                                 </div>
                              ) : null}
                           </article>
                        );
                     })}
                  </div>
               )}
            </div>
      </section>
   );
}
