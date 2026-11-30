import { useEffect, useId, useRef } from "react";
import Button from "../ui/Button";

// The native HTML dialog supplies modal focus containment and background inertness,
// while the content and controls use TruthLens styling.
export default function PublicationConfirmDialog({ confirmation, onClose, busy = false }) {
   const ref = useRef(null);
   const cancelRef = useRef(null);
   const title = useId();
   const description = useId();
   useEffect(() => {
      const dialog = ref.current;
      const previous = document.activeElement;
      dialog.showModal();
      cancelRef.current?.focus();
      return () => {
         if (dialog.open) dialog.close();
         if (previous?.isConnected) previous.focus();
      };
   }, []);
   return <dialog ref={ref} className="partner-confirm-dialog" aria-labelledby={title} aria-describedby={description}
      onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
      <h2 id={title}>{confirmation.title}</h2>
      <p id={description}>{confirmation.message}</p>
      <div className="partner-confirm-actions">
         <Button ref={cancelRef} variant="secondary" disabled={busy} onClick={onClose}>Cancel</Button>
         <Button variant={confirmation.destructive ? "destructive" : "primary"} disabled={busy} onClick={confirmation.action}>{confirmation.label}</Button>
      </div>
   </dialog>;
}
