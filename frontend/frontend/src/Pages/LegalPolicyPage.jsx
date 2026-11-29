import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import useLegalPreviewDocuments from "../hooks/useLegalPreviewDocuments";
import { documentPath, matchesDocumentQuery } from "../utils/legalPolicyPreview";
import { activePolicySection } from "../utils/communityGovernanceNavigation";
import "../components/legal/LegalPolicy.css";

export default function LegalPolicyPage({ documentKey }) {
   const { documents, loading, error, retry } = useLegalPreviewDocuments();
   const { search, hash } = useLocation();
   const policy = documents?.[documentKey];
   const title = documentKey === "terms" ? "Terms of Use" : "Privacy Policy";
   const articleRef = useRef(null);
   const anchorPositionRef = useRef(null);
   const [activeSection, setActiveSection] = useState("");
   const ready = Boolean(policy && matchesDocumentQuery(policy, search));

   useEffect(() => {
      if (!ready) return;
      anchorPositionRef.current = null;
      const frame = window.requestAnimationFrame(() => {
         if (!hash) {
            window.scrollTo({ top: 0, left: 0, behavior: "instant" });
            return;
         }
         const target = Array.from(articleRef.current?.querySelectorAll("section[id]") || [])
            .find((section) => "#" + section.id === hash);
         if (!target) return;
         target.scrollIntoView({ block: "start", behavior: "instant" });
         // Near the end, the browser may be unable to align the requested section
         // with the reading line. Keep its highlight until the reader scrolls again.
         anchorPositionRef.current = { id: target.id, y: window.scrollY };
         setActiveSection(target.id);
         target.focus({ preventScroll: true });
      });
      return () => window.cancelAnimationFrame(frame);
   }, [ready, policy, search, hash]);

   useEffect(() => {
      if (!ready) return;
      let frame = 0;
      const update = () => {
         frame = 0;
         const sections = Array.from(articleRef.current?.querySelectorAll("section[id]") || []);
         const anchor = anchorPositionRef.current;
         if (anchor && Math.abs(window.scrollY - anchor.y) <= 1) {
            setActiveSection(anchor.id);
            return;
         }
         anchorPositionRef.current = null;
         setActiveSection(activePolicySection(sections.map((section) => ({
            id: section.id, top: section.getBoundingClientRect().top,
         }))));
      };
      const schedule = () => { if (!frame) frame = window.requestAnimationFrame(update); };
      const resize = () => {
         anchorPositionRef.current = null;
         schedule();
      };
      schedule();
      window.addEventListener("scroll", schedule, { passive: true });
      window.addEventListener("resize", resize);
      return () => {
         window.removeEventListener("scroll", schedule);
         window.removeEventListener("resize", resize);
         window.cancelAnimationFrame(frame);
      };
   }, [ready, policy, search, hash]);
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
                  {policy.sections.map((section, index) => (
                     <Link key={section.id} to={search + "#" + section.id}
                        aria-current={(activeSection || policy.sections[0]?.id) === section.id ? "location" : undefined}>
                        {index + 1}. {section.title}
                     </Link>
                  ))}
               </nav>
            </aside>
            <article className="legal-policy-article" ref={articleRef}>
               {policy.sections.map((section, index) => (
                  <section id={section.id} key={section.id} tabIndex={-1}>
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
