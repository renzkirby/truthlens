import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Ellipsis, Flag, Link2 } from "lucide-react";
import { useAuth } from "../../hooks/useAuth";
import { useNotification } from "../../hooks/useNotification";
import { buildApiUrl } from "../../utils/api";
import { publicationLabel } from "../../utils/partnerPublishing";
import { userFacingErrorMessage } from "../../utils/userFacingError";
import CommunityReportDialog from "../community/CommunityReportDialog";
import IconButton from "../ui/IconButton";

// Ordinary disclosure buttons retain native Tab navigation, rather than
// advertising ARIA menu semantics without implementing their keyboard model.
export default function PublicationOptions({ post, onCopyLink, disabled = false }) {
   const { user, authFetch } = useAuth();
   const { addToast } = useNotification();
   const [open, setOpen] = useState(false);
   const [reporting, setReporting] = useState(false);
   const [busy, setBusy] = useState(false);
   const submitting = useRef(false);
   const root = useRef(null);
   const trigger = useRef(null);
   const panel = useRef(null);
   const id = useId();
   const kind = publicationLabel(post).toLowerCase();
   // Same identity rule as useCommunityAccess.canReport; restricted contributors
   // may still report. Avoid one restriction-expiry timer per feed card.
   const canReport = Boolean(user && user.community_identity?.can_participate !== false);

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
            <button type="button" onClick={() => { closeMenu(); onCopyLink(); }}><Link2 size={16} aria-hidden="true"/> Copy link</button>
            {canReport && <button type="button" onClick={() => { closeMenu(); setReporting(true); }}><Flag size={16} aria-hidden="true"/> Report {kind}</button>}
         </div>}
      </div>
      {reporting && canReport && createPortal(
         <CommunityReportDialog open busy={busy} targetLabel={kind} partnerPublication
            returnFocusRef={trigger} onClose={() => { if (!submitting.current) setReporting(false); }} onSubmit={submitReport}/>,
         document.body,
      )}
   </>;
}
