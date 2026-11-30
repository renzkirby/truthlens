import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../../hooks/useAuth";
import { buildApiUrl } from "../../utils/api";
import { agreementMatches, documentPath, canRetryPolicyLoad, policyStatusFromResponse, isPolicyAgreementError, policyStateForSession } from "../../utils/legalPolicyPreview";
import LegalAgreementCheckbox from "./LegalAgreementCheckbox";
import LegalPolicyLinks from "./LegalPolicyLinks";
import Button from "../ui/Button";
import AuthRouteLoader from "../AuthRouteLoader";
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

function PolicyLoadError({ onRetry, onSignOut }) {
   return (
      <div className="legal-gate-state">
         <h1>Our Terms and Privacy Policy</h1>
         <p role="alert">We couldn't load the policies. Please try again.</p>
         <Button type="button" onClick={onRetry}>Try again</Button>
         <LegalPolicyLinks newTab />
         <a className="legal-contact-link" href="mailto:truthlens.dev@gmail.com">Contact us about your privacy</a>
         <button type="button" className="legal-text-button" onClick={onSignOut}>Sign out</button>
      </div>
   );
}

const PolicySessionContext = createContext(null);

export function LegalPolicySessionProvider({ children }) {
   const { authFetch, logout, user, loading, sessionGeneration } = useAuth();
   const session = !loading && user?.id != null ? sessionGeneration + ":" + user.id : null;
   const [stored, setStored] = useState(null);
   const [requested, setRequested] = useState(null);
   const [attempt, setAttempt] = useState(0);
   const activeSessionRef = useRef(null);
   const state = policyStateForSession(stored, session);
   useLayoutEffect(() => {
      activeSessionRef.current = session;
      return () => { activeSessionRef.current = null; };
   }, [session]);
   useEffect(() => {
      if (session === null) {
         setStored(null);
         setRequested(null);
      }
   }, [session]);
   const endpoint = buildApiUrl("legal/acceptance/");
   const start = useCallback(() => { if (session !== null) setRequested(session); }, [session]);
   const retry = useCallback(() => {
      if (session === null) return;
      setStored({ session, state: { kind: "loading" } });
      setAttempt((value) => value + 1);
   }, [session]);

   useEffect(() => {
      if (session === null || requested !== session) return;
      let cancelled = false;
      let retryTimer;
      const update = (state) => { if (!cancelled && activeSessionRef.current === session) setStored({ session, state }); };
      const load = async (retried = false) => {
         try {
            update(policyStatusFromResponse(await authFetch(endpoint)));
         } catch (error) {
            if (cancelled) return;
            if (!retried && canRetryPolicyLoad(error)) {
               retryTimer = window.setTimeout(() => load(true), 750);
               return;
            }
            update({ kind: "error" });
         }
      };
      update({ kind: "loading" });
      load();
      return () => {
         cancelled = true;
         window.clearTimeout(retryTimer);
      };
   }, [authFetch, endpoint, attempt, requested, session]);

   const accept = async (agreement) => {
      if (session === null || activeSessionRef.current !== session) throw new Error("Authentication session changed");
      try {
         const data = await authFetch(endpoint, { method: "POST", body: agreement });
         if (activeSessionRef.current !== session) throw new Error("Authentication session changed");
         if (policyStatusFromResponse(data).kind !== "accepted") throw new Error("Agreement not recorded");
         setStored((previous) => previous?.session === session ? { session, state: { kind: "accepted" } } : previous);
      } catch (error) {
         if (activeSessionRef.current === session && isPolicyAgreementError(error?.status, error)) {
            setStored((previous) => previous?.session === session ? { session, state: { kind: "loading" } } : previous);
            setAttempt((value) => value + 1);
         }
         throw error;
      }
   };

   return <PolicySessionContext.Provider value={{ state, start, retry, accept, logout }}>{children}</PolicySessionContext.Provider>;
}

export default function LegalPolicyGate({ children }) {
   const { state, start, retry, accept, logout } = useContext(PolicySessionContext);
   useEffect(() => { start(); }, [start]);
   if (state.kind === "accepted") return children;
   if (state.kind === "required") {
      return <AgreementDialog key={state.documents.terms.digest + state.documents.privacy.digest} documents={state.documents} onAccept={accept} onSignOut={logout} />;
   }
   if (state.kind === "loading") return (
      <AuthRouteLoader>
         <button type="button" className="legal-text-button" onClick={logout}>Sign out</button>
      </AuthRouteLoader>
   );
   return <PolicyLoadError onRetry={retry} onSignOut={logout} />;
}
