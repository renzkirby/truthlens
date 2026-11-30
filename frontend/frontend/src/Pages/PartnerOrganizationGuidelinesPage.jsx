import { useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, useLocation, useSearchParams } from "react-router-dom";

import { useAuth } from "../hooks/useAuth";
import {
   partnerGovernanceDocuments,
   resolvePartnerGovernanceDocumentKey,
} from "../data/partnerGovernanceDocuments";
import { canAccessManagementConsole } from "../utils/management";
import { canAccessWorkspace } from "../utils/workspace";

import PolicyDocumentLayout, { PolicyDocumentMetadata } from "../components/policies/PolicyDocumentLayout";
import usePolicyNavigation from "../hooks/usePolicyNavigation";
import "./PartnerOrganizationGuidelinesPage.css";

function PolicyBlock({ block }) {
   if (block.type === "paragraph") {
      return <p>{block.text}</p>;
   }

   if (block.type === "list") {
      const ListTag = block.ordered ? "ol" : "ul";
      return (
         <ListTag>
            {block.items.map((item) => <li key={item}>{item}</li>)}
         </ListTag>
      );
   }

   if (block.type === "definitions") {
      return (
         <dl className="partner-guidelines-definitions">
            {block.items.map(({ term, description }) => (
               <div key={term}>
                  <dt>{term}</dt>
                  <dd>{description}</dd>
               </div>
            ))}
         </dl>
      );
   }

   if (block.type === "table") {
      return (
         <div className="partner-guidelines-table-wrap">
            <table className="partner-guidelines-table">
               <caption>{block.caption}</caption>
               <thead>
                  <tr>
                     {block.columns.map((column) => <th scope="col" key={column}>{column}</th>)}
                  </tr>
               </thead>
               <tbody>
                  {block.rows.map((row, rowIndex) => (
                     <tr key={`${block.caption}-${rowIndex}`}>
                        {row.map((cell, cellIndex) => (
                           <td key={`${rowIndex}-${cellIndex}`}>{cell}</td>
                        ))}
                     </tr>
                  ))}
               </tbody>
            </table>
         </div>
      );
   }

   if (block.type === "callout") {
      return (
         <aside className="partner-guidelines-callout">
            <strong>{block.title}</strong>
            <p>{block.text}</p>
         </aside>
      );
   }

   return null;
}

function PolicySection({ section }) {
   return (
      <section
         className="partner-guidelines-section"
         id={section.anchor}
         data-policy-section-id={section.id}
         tabIndex={-1}
      >
         <h2>{section.title}</h2>
         {section.blocks.map((block, index) => (
            <PolicyBlock block={block} key={`${section.id}-${index}`} />
         ))}
      </section>
   );
}

function PolicyMetadata({ document }) {
   const metadata = document.metadata || {};
   return (
      <PolicyDocumentMetadata fields={[
         ["Version", metadata.version || "Not recorded"],
         ["Status", metadata.status || "Not recorded"],
         ["Effective date", metadata.effectiveDate || "Pending approval and publication"],
         ["Last updated", metadata.lastUpdated || "Not recorded"],
      ]}>
         {document.changeHistory?.length ? (
            <details className="partner-guidelines-change-history">
               <summary>Change history</summary>
               <div>
                  {document.changeHistory.map((entry) => (
                     <article key={`${entry.version}-${entry.date}`}>
                        <strong>{entry.version} · {entry.date}</strong>
                        <p>{entry.summary}</p>
                     </article>
                  ))}
               </div>
            </details>
         ) : null}
      </PolicyDocumentMetadata>
   );
}

function PartnerOrganizationGuidelinesPage() {
   const { user } = useAuth();
   const [searchParams] = useSearchParams();
   const requestedDocument = searchParams.get("document") || "guidelines";
   const resolvedDocumentKey = resolvePartnerGovernanceDocumentKey(requestedDocument);
   const currentDocument = useMemo(
      () => partnerGovernanceDocuments.find((item) => item.key === resolvedDocumentKey)
         || partnerGovernanceDocuments[0],
      [resolvedDocumentKey],
   );
   const currentSections = useMemo(
      () => currentDocument.sections || [],
      [currentDocument],
   );
   const [showFloatingBack, setShowFloatingBack] = useState(false);
   const lastScrollYRef = useRef(0);
   const upwardDistanceRef = useRef(0);

   const location = useLocation();
   const publicView = location.pathname === "/partner-guidelines";
   const isPlatformAdmin = canAccessManagementConsole(user);
   const professionalIdentity = user?.community_identity?.professional_identity || null;
   const canView = publicView || isPlatformAdmin || Boolean(professionalIdentity);
   const managementView = location.pathname.startsWith("/management/");
   const navigation = usePolicyNavigation(canView && (!publicView || requestedDocument === "guidelines"), currentDocument.key);

   useEffect(() => {
      lastScrollYRef.current = window.scrollY;
      upwardDistanceRef.current = 0;

      const handleScroll = () => {
         const currentY = Math.max(window.scrollY, 0);
         const previousY = lastScrollYRef.current;
         const delta = currentY - previousY;

         if (currentY <= 96) {
            setShowFloatingBack(false);
            upwardDistanceRef.current = 0;
         } else if (delta < 0) {
            upwardDistanceRef.current += Math.abs(delta);
            if (upwardDistanceRef.current >= 28) {
               setShowFloatingBack(true);
            }
         } else if (delta > 0) {
            upwardDistanceRef.current = 0;
            setShowFloatingBack(false);
         }

         lastScrollYRef.current = currentY;
      };

      window.addEventListener("scroll", handleScroll, { passive: true });
      return () => window.removeEventListener("scroll", handleScroll);
   }, []);

   if (!canView) {
      return <Navigate to="/community" replace />;
   }

   if (publicView && requestedDocument !== "guidelines") {
      return <Navigate to="/partner-guidelines" replace />;
   }

   if (!publicView && (requestedDocument === "framework" || requestedDocument === "enforcement")) {
      return <Navigate to={`${location.pathname}?document=governance`} replace />;
   }

   const backTo = publicView
      ? "/partners/apply"
      : managementView
         ? "/management"
         : canAccessWorkspace(user)
            ? "/workspace"
            : "/community";
   const backLabel = publicView
      ? "Partnership application"
      : managementView
         ? "Management Console"
         : canAccessWorkspace(user)
            ? "Verification Workspace"
            : "Community";

   return (
      <div className="partner-guidelines-page">
         {!publicView && (
            <Link className={`partner-guidelines-floating-back ${showFloatingBack ? "is-visible" : ""}`}
               to={backTo} aria-hidden={!showFloatingBack} tabIndex={showFloatingBack ? 0 : -1}>
               ← {backLabel}
            </Link>
         )}
         <PolicyDocumentLayout eyebrow="TruthLens Partner Governance" title={currentDocument.title}
            description={currentDocument.intro} sections={currentSections.map((section) => [section.anchor, section.title])}
            navigation={navigation} search={location.search} current="/partner-guidelines"
            back={<Link className="partner-guidelines-sidebar-back" to={backTo}>← {backLabel}</Link>}
            headerExtra={<div className="partner-guidelines-access-note">
               <strong>Read-only policy</strong>
               <p>{currentDocument.key === "guidelines"
                  ? "These Guidelines define the professional and organizational standards expected of Partner Organizations and members using professional privileges."
                  : "This Policy defines how TruthLens classifies and handles material Partner governance concerns. It reflects the current implemented governance model and its documented limitations."}</p>
            </div>}
            related={!publicView ? (
               <div className="partner-governance-documents">
                  <strong className="policy-document-rail-heading">Governance documents</strong>
                  {partnerGovernanceDocuments.map((item) => {
                     const href = item.key === "guidelines" ? location.pathname : location.pathname + "?document=" + item.key;
                     return <Link key={item.key} to={href} aria-current={currentDocument.key === item.key ? "page" : undefined}
                        className={`partner-governance-document-card ${currentDocument.key === item.key ? "is-current" : ""}`}>
                        <strong>{item.title}</strong><p>{item.description}</p>
                     </Link>;
                  })}
                  <p className="partner-guidelines-sidebar__note">The Guidelines define Partner standards. The Governance &amp; Enforcement Policy defines how material concerns are handled.</p>
               </div>
            ) : null}>
            <article className="partner-guidelines-document policy-document-body" ref={navigation.articleRef}>
               {currentSections.map((section) => <PolicySection section={section} key={section.id} />)}
               <PolicyMetadata document={currentDocument} />
            </article>
         </PolicyDocumentLayout>
      </div>
   );
}

export default PartnerOrganizationGuidelinesPage;
