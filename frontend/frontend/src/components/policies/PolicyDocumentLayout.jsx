import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import "./PolicyDocument.css";

export function PolicyTableOfContents({ sections, activeSection, onSectionClick, search = "", back }) {
   const detailsRef = useRef(null);
   const railRef = useRef(null);
   const activeId = sections.some(([id]) => id === activeSection) ? activeSection : sections[0]?.[0];
   useEffect(() => {
      const rail = railRef.current;
      const active = rail?.querySelector('.policy-document-toc-desktop a[aria-current="location"]');
      if (!rail || !active || !active.getClientRects().length) return;
      const bounds = rail.getBoundingClientRect();
      const linkBounds = active.getBoundingClientRect();
      if (linkBounds.bottom > bounds.bottom) rail.scrollTop += linkBounds.bottom - bounds.bottom;
      else if (linkBounds.top < bounds.top) rail.scrollTop -= bounds.top - linkBounds.top;
   }, [activeId]);
   const links = () => sections.map(([id, label]) => (
      <Link key={id} to={search + "#" + encodeURIComponent(id)}
         aria-current={activeId === id ? "location" : undefined}
         onClick={() => {
            if (detailsRef.current) detailsRef.current.open = false;
            window.requestAnimationFrame(() => onSectionClick(id));
         }}>{label}</Link>
   ));
   return (
      <aside ref={railRef} className="policy-document-toc" aria-label="On this page">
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

export default function PolicyDocumentLayout({ eyebrow, title, description, sections, activeSection, onSectionClick, search, current, related, back, headerExtra, draft = false, children }) {
   return (
      <div className="policy-document-page">
         <div className="policy-document-layout">
            <PolicyTableOfContents sections={sections} activeSection={activeSection} onSectionClick={onSectionClick} search={search} back={back} />
            <div className="policy-document-main">
               <header className="policy-document-header">
                  <span>{eyebrow}</span>
                  <h1>{title}</h1>
                  <p>{description}</p>
                  {draft && <p className="policy-document-draft-note">Draft — not yet formally adopted.</p>}
                  {headerExtra}
               </header>
               {children}
            </div>
            <PolicyRelatedDocuments current={current}>{related}</PolicyRelatedDocuments>
         </div>
      </div>
   );
}
