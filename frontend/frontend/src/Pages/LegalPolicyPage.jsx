import { useEffect } from "react";
import { Link, useLocation } from "react-router-dom";
import useLegalPreviewDocuments from "../hooks/useLegalPreviewDocuments";
import { documentPath, matchesDocumentQuery } from "../utils/legalPolicyPreview";
import "../components/legal/LegalPolicy.css";

export default function LegalPolicyPage({ documentKey }) {
   const { documents, loading, error, retry } = useLegalPreviewDocuments();
   const { search, hash } = useLocation();
   const policy = documents?.[documentKey];
   const title = documentKey === "terms" ? "Terms of Use" : "Privacy Policy";
   useEffect(() => {
      if (!policy || !matchesDocumentQuery(policy, search) || !policy.sections.some((section) => "#" + section.id === hash)) return;
      const frame = window.requestAnimationFrame(() => document.getElementById(hash.slice(1))?.scrollIntoView({ block: "start" }));
      return () => window.cancelAnimationFrame(frame);
   }, [policy, search, hash]);
   if (loading || error || !policy || !matchesDocumentQuery(policy, search)) {
      return (
         <main className="legal-gate-state">
            <h1>{title}</h1>
            {loading ? <p role="status">Loading document…</p> : error ? (
               <><p role="alert">The draft document is unavailable.</p><button type="button" onClick={retry}>Try again</button></>
            ) : (
               <><p role="alert">This document version is unavailable.</p><Link to={documentPath(documentKey)}>View current draft</Link></>
            )}
         </main>
      );
   }
   return (
      <div className="legal-policy-page">
         <header className="legal-policy-heading">
            <span>Legal and policies</span>
            <h1>{policy.title}</h1>
            <p>{documentKey === "terms" ? "Understand the terms that govern your use of TruthLens." : "Understand how TruthLens handles your information."}</p>
            <p className="legal-preview-note" role="note">Development draft — not adopted or effective.</p>
         </header>
         <div className="legal-policy-layout">
            <aside className="legal-policy-rail">
               <strong>On this page</strong>
               <nav aria-label="On this page">
                  {policy.sections.map((section, index) => <a key={section.id} href={"#" + section.id}>{index + 1}. {section.title}</a>)}
               </nav>
            </aside>
            <article className="legal-policy-article">
               {policy.sections.map((section, index) => (
                  <section id={section.id} key={section.id}>
                     <h2>{index + 1}. {section.title}</h2>
                     {section.body.split("\n\n").map((paragraph, i) => <p key={i}>{paragraph}</p>)}
                     {section.title === "Contact Us" && <a href="mailto:truthlens.dev@gmail.com">Email TruthLens</a>}
                  </section>
               ))}
               <footer className="legal-policy-metadata">
                  <p>Version {policy.version}</p>
                  <p>Effective date: {policy.effective_date || "Not yet adopted"}</p>
               </footer>
            </article>
            <aside className="legal-policy-rail">
               <strong>Related documents</strong>
               <nav aria-label="Related documents">
                  <Link to={documentPath(documentKey === "terms" ? "privacy" : "terms")}>{documentKey === "terms" ? "Privacy Policy" : "Terms of Use"}</Link>
                  <Link to="/community-guidelines">Community Guidelines</Link>
                  <Link to="/partner-guidelines">Partner Guidelines</Link>
               </nav>
            </aside>
         </div>
      </div>
   );
}
