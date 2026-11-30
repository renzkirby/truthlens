import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Ellipsis, Flag, Link2, Pencil, Trash2 } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../hooks/useAuth";
import { useNotification } from "../../hooks/useNotification";
import { buildApiUrl } from "../../utils/api";
import { publicationLabel, canManagePartnerPublications, publicationManagementActions, partnerPublishingPath } from "../../utils/partnerPublishing";
import { userFacingErrorMessage } from "../../utils/userFacingError";
import CommunityReportDialog from "../community/CommunityReportDialog";
import IconButton from "../ui/IconButton";
import PublicationConfirmDialog from "./PublicationConfirmDialog";

// Ordinary disclosure buttons retain native Tab navigation, rather than
// advertising ARIA menu semantics without implementing their keyboard model.
export default function PublicationOptions({ post, onCopyLink, onDeleted, disabled = false }) {
   const navigate = useNavigate();
   const { user, authFetch } = useAuth();
   const { addToast } = useNotification();
   const [open, setOpen] = useState(false);
   const [reporting, setReporting] = useState(false);
   const [busy, setBusy] = useState(false);
   const [managed,setManaged] = useState(null);
   const [checking,setChecking] = useState(false);
   const [confirmation,setConfirmation] = useState(null);
   const submitting = useRef(false);
   const root = useRef(null);
   const trigger = useRef(null);
   const panel = useRef(null);
   const id = useId();
   const kind = publicationLabel(post).toLowerCase();
   // Public projections contain only a viewer-specific permission, never
   // the personal identity of the publisher. Missing permission fails closed.
   const canReport = Boolean(user && user.community_identity?.can_participate !== false && post.can_report === true);
   const organizationId = post.organization?.id;
   const eligible = canManagePartnerPublications(user, organizationId);
   const scope = `${user?.id || "guest"}:${organizationId}:${post.id}`;
   const managementEndpoint = buildApiUrl(`organizations/${encodeURIComponent(organizationId)}/posts/${encodeURIComponent(post.id)}/`);
   const actions = eligible && managed?.scope === scope ? managed.actions : null;

   // A single lazy read per menu opening, never one request per visible card.
   useEffect(() => {
      setManaged(null); setChecking(false);
      if (!open || !eligible) return;
      let live = true;
      setChecking(true);
      authFetch(managementEndpoint).then(data=>{
         if (live) setManaged({scope,actions:publicationManagementActions(post,data)});
      }).catch(()=>{
         // Fail closed. Public copy/report options remain usable.
         if (live) setManaged(null);
      }).finally(()=>{if(live)setChecking(false);});
      return ()=>{live=false;};
   },[open,eligible,scope,managementEndpoint,authFetch,post.id,organizationId]);

   useEffect(() => {
      if (!open) return;
      function outside(event) {
         if (!root.current?.contains(event.target)) setOpen(false);
      }
      function escape(event) {
         if (event.key !== "Escape") return;
         event.preventDefault();
         setOpen(false);
         trigger.current?.focus();
      }
      document.addEventListener("pointerdown", outside);
      document.addEventListener("keydown", escape);
      return () => {
         document.removeEventListener("pointerdown", outside);
         document.removeEventListener("keydown", escape);
      };
   }, [open]);

   function closeMenu() {
      setOpen(false);
      trigger.current?.focus();
   }

   function editPublication() {
      if (!actions?.canEdit || busy || disabled) return;
      closeMenu();
      navigate(`${partnerPublishingPath(organizationId)}?edit=${encodeURIComponent(post.id)}`);
   }

   function confirmDelete() {
      if (!actions?.canRemove || !onDeleted || busy || disabled) return;
      const revision=actions.revision;
      closeMenu();
      setConfirmation({scope,revision});
   }

   async function deletePublication() {
      if (!confirmation || confirmation.scope!==scope || !eligible || submitting.current || disabled) return;
      submitting.current=true; setBusy(true);
      try {
         await authFetch(managementEndpoint,{method:"DELETE",body:{expected_revision:confirmation.revision}});
         setConfirmation(null);
         addToast({type:"success",message:`${publicationLabel(post)} deleted.`});
         onDeleted?.();
      } catch (error) {
         setConfirmation(null);
         addToast({type:"error",message:userFacingErrorMessage(error,{fallback:"We couldn't delete this publication.",conflictMessage:"This publication changed. Open its options again before deleting."})});
      } finally {submitting.current=false;setBusy(false);}
   }

   async function submitReport(values) {
      if (submitting.current || !canReport || !reporting) return;
      submitting.current = true;
      setBusy(true);
      try {
         await authFetch(buildApiUrl(`partner-posts/${post.id}/report/`), { method: "POST", body: values });
         setReporting(false);
         addToast({ type: "success", message: "Your report has been submitted to Platform Safety." });
      } catch (error) {
         addToast({ type: "error", message: userFacingErrorMessage(error, { fallback: "We couldn't submit your report." }) });
      } finally {
         submitting.current = false;
         setBusy(false);
      }
   }

   return <>
      <div className="partner-publication-options" ref={root}
         onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}>
         <IconButton ref={trigger} icon={<Ellipsis size={20}/>} aria-label={`Options for this ${kind}`}
            aria-expanded={open} aria-controls={open ? id : undefined} disabled={disabled || busy}
            onClick={() => setOpen(value => !value)}
            onKeyDown={event => {
               if (event.key !== "ArrowDown") return;
               event.preventDefault();
               setOpen(true);
               requestAnimationFrame(() => panel.current?.querySelector("button")?.focus());
            }}/>
         {open && <div id={id} ref={panel} className="partner-publication-options-panel"
            onKeyDown={event => {
               if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
               const buttons = Array.from(event.currentTarget.querySelectorAll("button:not([disabled])"));
               if (!buttons.length) return;
               event.preventDefault();
               const current = buttons.indexOf(document.activeElement);
               const index = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 :
                  (current + (event.key === "ArrowDown" ? 1 : -1) + buttons.length) % buttons.length;
               buttons[index]?.focus();
            }}>
            {checking && eligible && <span className="partner-options-status" role="status">Checking permissions…</span>}
            {actions?.canEdit && <button type="button" onClick={editPublication}><Pencil size={16} aria-hidden="true"/> Edit {kind}</button>}
            <button type="button" onClick={() => { closeMenu(); onCopyLink(); }}><Link2 size={16} aria-hidden="true"/> Copy link</button>
            {canReport && <button type="button" onClick={() => { closeMenu(); setReporting(true); }}><Flag size={16} aria-hidden="true"/> Report {kind}</button>}
            {actions?.canRemove && onDeleted && <button className="partner-options-delete" type="button" onClick={confirmDelete}><Trash2 size={16} aria-hidden="true"/> Delete {kind}</button>}
         </div>}
      </div>
      {confirmation && confirmation.scope===scope && eligible && createPortal(
         <PublicationConfirmDialog busy={busy} onClose={()=>{if(!submitting.current)setConfirmation(null);}} confirmation={{title:`Delete ${kind}?`,message:`This ${kind} will be removed from the Community and your organization’s public profile. Its publication history will be retained for accountability.`,label:`Delete ${kind}`,destructive:true,action:deletePublication}}/>,document.body)}
      {reporting && canReport && createPortal(
         <CommunityReportDialog open busy={busy} targetLabel={kind} partnerPublication
            returnFocusRef={trigger} onClose={() => { if (!submitting.current) setReporting(false); }} onSubmit={submitReport}/>,
         document.body,
      )}
   </>;
}
