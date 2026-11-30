import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { activePolicySection, normalizePolicyHash } from "../../utils/communityGovernanceNavigation";
import "./PolicyDocument.css";

export function usePolicyNavigation(ready, identity) {
   const { hash } = useLocation();
   const articleRef = useRef(null);
   const pinned = useRef(null);
   const [activeSection, setActiveSection] = useState("");
   useEffect(() => {
      if (!ready) return;
      pinned.current = null;
      const frame = window.requestAnimationFrame(() => {
         const sections = Array.from(articleRef.current?.querySelectorAll("section[id]") || []);
         const target = sections.find((section) => section.id === normalizePolicyHash(hash));
         if (target) {
            target.scrollIntoView({ block: "start", behavior: "instant" });
            target.focus({ preventScroll: true });
            pinned.current = { id: target.id, y: window.scrollY };
            setActiveSection(target.id);
         } else if (!hash) {
            window.scrollTo({ top: 0, left: 0, behavior: "instant" });
            setActiveSection(sections[0]?.id || "");
         }
      });
      return () => window.cancelAnimationFrame(frame);
   }, [ready, identity, hash]);

   useEffect(() => {
      if (!ready) return;
      let frame = 0;
      const update = () => {
         frame = 0;
         const sections = Array.from(articleRef.current?.querySelectorAll("section[id]") || []);
         if (pinned.current && Math.abs(window.scrollY - pinned.current.y) <= 1) {
            setActiveSection(pinned.current.id);
            return;
         }
         pinned.current = null;
         setActiveSection(activePolicySection(sections.map((section) => ({ id: section.id, top: section.getBoundingClientRect().top }))));
      };
      const schedule = () => { if (!frame) frame = window.requestAnimationFrame(update); };
      const resize = () => { pinned.current = null; schedule(); };
      schedule();
      window.addEventListener("scroll", schedule, { passive: true });
      window.addEventListener("resize", resize);
      return () => {
         window.removeEventListener("scroll", schedule);
         window.removeEventListener("resize", resize);
         window.cancelAnimationFrame(frame);
      };
   }, [ready, identity, hash]);

   const onSectionClick = (id) => {
      // A second click on an unchanged hash must still navigate.
      if (normalizePolicyHash(hash) !== id) return;
      const target = Array.from(articleRef.current?.querySelectorAll("section[id]") || []).find((section) => section.id === id);
      if (target) {
         target.scrollIntoView({ block: "start", behavior: "instant" });
         target.focus({ preventScroll: true });
         pinned.current = { id, y: window.scrollY };
         setActiveSection(id);
      }
   };
   return { articleRef, activeSection, onSectionClick };
}

export function PolicyTableOfContents({ sections, navigation, search = "", back }) {
   const detailsRef = useRef(null);
   const links = () => sections.map(([id, label]) => (
      <Link key={id} to={search + "#" + encodeURIComponent(id)}
         aria-current={(navigation.activeSection || sections[0]?.[0]) === id ? "location" : undefined}
         onClick={() => {
            if (detailsRef.current) detailsRef.current.open = false;
            navigation.onSectionClick(id);
         }}>{label}</Link>
   ));
   return (
      <aside className="policy-document-toc" aria-label="On this page">
         {back}
         <div className="policy-document-toc-desktop">
            <strong className="policy-document-rail-heading">On this page</strong>
            <nav aria-label="Document sections">{links()}</nav>
         </div>
         <details className="policy-document-toc-mobile" ref={detailsRef}>
            <summary>On this page</summary>
            <nav aria-label="Document sections">{links()}</nav>
         </details>
      </aside>
   );
}

const publicDocuments = [
   ["/terms-of-use", "Terms of Use"],
   ["/privacy-policy", "Privacy Policy"],
   ["/community-guidelines", "Community Guidelines"],
   ["/partner-guidelines", "Partner Guidelines"],
];
export function PolicyRelatedDocuments({ current, children }) {
   return (
      <aside className="policy-document-related" aria-label="Related documents">
         <strong className="policy-document-rail-heading">Related documents</strong>
         <nav aria-label="Related public policies">
            {publicDocuments.filter(([href]) => href !== current).map(([href, title]) => <Link key={href} to={href}>{title}</Link>)}
         </nav>
         {children}
      </aside>
   );
}

export function PolicyDocumentMetadata({ fields, children }) {
   return (
      <footer className="policy-document-metadata">
         <h2>Document information</h2>
         <dl>{fields.filter(([, value]) => value != null && value !== "").map(([label, value]) => (
            <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
         ))}</dl>
         {children}
      </footer>
   );
}

export default function PolicyDocumentLayout({ eyebrow, title, description, sections, navigation, search, current, related, back, headerExtra, children }) {
   return (
      <div className="policy-document-page">
         <div className="policy-document-layout">
            <PolicyTableOfContents sections={sections} navigation={navigation} search={search} back={back} />
            <div className="policy-document-main">
               <header className="policy-document-header">
                  <span>{eyebrow}</span>
                  <h1>{title}</h1>
                  <p>{description}</p>
                  {headerExtra}
               </header>
               {children}
            </div>
            <PolicyRelatedDocuments current={current}>{related}</PolicyRelatedDocuments>
         </div>
      </div>
   );
}
