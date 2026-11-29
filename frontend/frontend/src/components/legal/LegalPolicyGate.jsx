import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../../hooks/useAuth";
import { buildApiUrl } from "../../utils/api";
import { agreementFor, agreementMatches, documentPath, canRetryPolicyLoad } from "../../utils/legalPolicyPreview";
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
         setError("We couldn't record your acknowledgment. Please review the documents and try again.");
      } finally {
         busyRef.current = false;
         setBusy(false);
      }
   };

   return (
      <dialog ref={dialogRef} className="legal-agreement-dialog" aria-labelledby="legal-dialog-title" onCancel={(event) => event.preventDefault()}>
         <form onSubmit={submit}>
            <p className="legal-preview-note">Draft documents — acknowledgment is not legal agreement or consent to data processing.</p>
            <h1 id="legal-dialog-title" tabIndex={-1} autoFocus>Our Terms and Privacy Policy</h1>
            <p>Before continuing, review our draft documents about how TruthLens works and how we handle your information.</p>
            <div className="legal-dialog-documents">
               <Link to={documentPath("terms", documents.terms)} target="_blank" rel="noopener noreferrer">Terms of Use <span aria-hidden="true">↗</span></Link>
               <Link to={documentPath("privacy", documents.privacy)} target="_blank" rel="noopener noreferrer">Privacy Policy <span aria-hidden="true">↗</span></Link>
            </div>
            <LegalAgreementCheckbox documents={documents} agreement={agreement} onChange={setAgreement} disabled={busy} />
            {error && <p role="alert" className="legal-preview-error">{error}</p>}
            <Button type="submit" fullWidth disabled={busy || !agreementMatches(agreement, documents)} loading={busy}>Acknowledge and continue</Button>
            <button type="button" className="legal-text-button" onClick={onSignOut}>Sign out</button>
            <a className="legal-contact-link" href="mailto:truthlens.dev@gmail.com">Contact us about your privacy</a>
         </form>
      </dialog>
   );
}

function PolicyLoadDialog({ loading, onRetry, onSignOut }) {
   const dialogRef = useRef(null);
   useEffect(() => {
      const dialog = dialogRef.current;
      dialog.showModal();
      return () => { if (dialog.open) dialog.close(); };
   }, []);
   return (
      <dialog ref={dialogRef} className="legal-agreement-dialog" aria-labelledby="legal-load-title" onCancel={(event) => event.preventDefault()}>
         <div className="legal-load-content">
            <h1 id="legal-load-title" tabIndex={-1} autoFocus>Our Terms and Privacy Policy</h1>
            {loading ? <p role="status">Loading your policy review…</p> : (
               <>
                  <p role="alert">We couldn't load the policies. Please try again.</p>
                  <Button type="button" fullWidth onClick={onRetry}>Try again</Button>
               </>
            )}
            <LegalPolicyLinks newTab />
            <a className="legal-contact-link" href="mailto:truthlens.dev@gmail.com">Contact us about your privacy</a>
            <button type="button" className="legal-text-button" onClick={onSignOut}>Sign out</button>
         </div>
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
      let retryTimer;
      const load = async (retried = false) => {
         try {
            const data = await authFetch(endpoint);
            if (cancelled) return;
            if (data?.preview !== true || !agreementFor(data.documents) || typeof data.required !== "boolean") {
               setState({ kind: "error" });
               return;
            }
            setState(data.required ? { kind: "required", documents: data.documents } : { kind: "accepted" });
         } catch (error) {
            if (cancelled) return;
            // Retry a transient read once, without resubmitting agreement or
            // bypassing authentication. The original request may have failed
            // during a development server restart or temporary network outage.
            if (!retried && canRetryPolicyLoad(error)) {
               retryTimer = window.setTimeout(() => load(true), 750);
               return;
            }
            setState({ kind: "error" });
         }
      };
      load();
      return () => {
         cancelled = true;
         window.clearTimeout(retryTimer);
      };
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
      <PolicyLoadDialog
         loading={state.kind === "loading"}
         onRetry={() => { setState({ kind: "loading" }); setAttempt((value) => value + 1); }}
         onSignOut={logout}
      />
   );
}
