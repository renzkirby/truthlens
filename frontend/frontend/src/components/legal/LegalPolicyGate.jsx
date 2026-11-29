import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../../hooks/useAuth";
import { buildApiUrl } from "../../utils/api";
import { agreementFor, agreementMatches, documentPath } from "../../utils/legalPolicyPreview";
import LegalAgreementCheckbox from "./LegalAgreementCheckbox";
import LegalPolicyLinks from "./LegalPolicyLinks";
import Button from "../ui/Button";
import "./LegalPolicy.css";

function AgreementDialog({ documents, onAccept, onSignOut }) {
   const dialogRef = useRef(null);
   const [agreement, setAgreement] = useState(null);
   const [busy, setBusy] = useState(false);
   const [error, setError] = useState("");
   const busyRef = useRef(false);

   useEffect(() => {
      const dialog = dialogRef.current;
      dialog.showModal();
      return () => { if (dialog.open) dialog.close(); };
   }, []);

   const submit = async (event) => {
      event.preventDefault();
      if (busyRef.current || !agreementMatches(agreement, documents)) return;
      busyRef.current = true;
      setBusy(true);
      setError("");
      try {
         await onAccept(agreement);
      } catch {
         setAgreement(null);
         setError("We couldn't record your agreement. Please review the documents and try again.");
      } finally {
         busyRef.current = false;
         setBusy(false);
      }
   };

   return (
      <dialog ref={dialogRef} className="legal-agreement-dialog" aria-labelledby="legal-dialog-title" onCancel={(event) => event.preventDefault()}>
         <form onSubmit={submit}>
            <p className="legal-preview-note">Development preview — not legally effective.</p>
            <h1 id="legal-dialog-title">Our Terms and Privacy Policy</h1>
            <p>Before continuing, review how TruthLens works and how we handle your information.</p>
            <div className="legal-dialog-documents">
               <Link to={documentPath("terms", documents.terms)} target="_blank" rel="noopener noreferrer">Terms of Use <span aria-hidden="true">↗</span></Link>
               <Link to={documentPath("privacy", documents.privacy)} target="_blank" rel="noopener noreferrer">Privacy Policy <span aria-hidden="true">↗</span></Link>
            </div>
            <LegalAgreementCheckbox documents={documents} agreement={agreement} onChange={setAgreement} disabled={busy} />
            {error && <p role="alert" className="legal-preview-error">{error}</p>}
            <Button type="submit" fullWidth disabled={busy || !agreementMatches(agreement, documents)} loading={busy}>Agree and continue</Button>
            <button type="button" className="legal-text-button" onClick={onSignOut}>Sign out</button>
            <a className="legal-contact-link" href="mailto:truthlens.dev@gmail.com">Contact us about your privacy</a>
         </form>
      </dialog>
   );
}

export default function LegalPolicyGate({ children }) {
   const { authFetch, logout } = useAuth();
   const [state, setState] = useState({ kind: "loading" });
   const [attempt, setAttempt] = useState(0);
   const endpoint = buildApiUrl("legal/acceptance/");

   useEffect(() => {
      let cancelled = false;
      authFetch(endpoint).then((data) => {
         if (cancelled) return;
         if (data?.preview !== true || !agreementFor(data.documents) || typeof data.required !== "boolean") throw new Error("Invalid legal preview");
         setState(data.required ? { kind: "required", documents: data.documents } : { kind: "accepted" });
      }).catch(() => { if (!cancelled) setState({ kind: "error" }); });
      return () => { cancelled = true; };
   }, [authFetch, endpoint, attempt]);

   const accept = async (agreement) => {
      try {
         const data = await authFetch(endpoint, { method: "POST", body: agreement });
         if (data?.preview !== true || data.required !== false) throw new Error("Agreement not recorded");
         setState({ kind: "accepted" });
      } catch (error) {
         if (error?.status === 400) {
            setState({ kind: "loading" });
            setAttempt((value) => value + 1);
         }
         throw error;
      }
   };

   if (state.kind === "accepted") return children;
   if (state.kind === "required") {
      return <AgreementDialog key={state.documents.terms.digest + state.documents.privacy.digest} documents={state.documents} onAccept={accept} onSignOut={logout} />;
   }
   return (
      <main className="legal-gate-state">
         <h1>Our Terms and Privacy Policy</h1>
         {state.kind === "loading" ? <p role="status">Loading your policy agreement…</p> : (
            <>
               <p role="alert">The policy preview could not be loaded.</p>
               <Button type="button" onClick={() => { setState({ kind: "loading" }); setAttempt((value) => value + 1); }}>Try again</Button>
            </>
         )}
         <LegalPolicyLinks newTab />
         <a href="mailto:truthlens.dev@gmail.com">Contact us</a>
         <button type="button" className="legal-text-button" onClick={logout}>Sign out</button>
      </main>
   );
}
