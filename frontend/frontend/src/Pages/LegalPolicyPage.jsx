import { Link, useLocation } from "react-router-dom";
import useLegalPreviewDocuments from "../hooks/useLegalPreviewDocuments";
import { documentPath, matchesDocumentQuery } from "../utils/legalPolicyPreview";
import PolicyDocumentLayout, { PolicyDocumentMetadata } from "../components/policies/PolicyDocumentLayout";
import usePolicyNavigation from "../hooks/usePolicyNavigation";
import Button from "../components/ui/Button";
import "../components/legal/LegalPolicy.css";

export default function LegalPolicyPage({ documentKey }) {
   const { documents, loading, error, status, retry } = useLegalPreviewDocuments({ allowCached: true });
   const { search } = useLocation();
   const policy = documents?.[documentKey];
   const title = documentKey === "terms" ? "Terms of Use" : "Privacy Policy";
   const ready = Boolean(policy && matchesDocumentQuery(policy, search));
   const navigation = usePolicyNavigation(ready, policy?.digest);
   if (loading || error || !ready) {
      return (
         <div className="legal-gate-state">
            <h1>{title}</h1>
            {loading ? <p role="status">Loading document…</p> : error ? (
               <><p role="alert">{status === 429 ? "Too many requests. Please wait a moment and try again." : "We couldn't load this document. Please try again."}</p><Button type="button" onClick={retry}>Try again</Button></>
            ) : (
               <><p role="alert">This document version is unavailable.</p><Link to={documentPath(documentKey)}>View current document</Link></>
            )}
         </div>
      );
   }
   return (
      <PolicyDocumentLayout eyebrow="TruthLens policies" title={policy.title}
         description={documentKey === "terms" ? "Review the terms for using TruthLens." : "Understand how TruthLens handles your information."}
         sections={policy.sections.map((section, index) => [section.id, (index + 1) + ". " + section.title])}
         navigation={navigation} search={search} current={documentPath(documentKey)}>
         <article className="policy-document-body" ref={navigation.articleRef}>
            {policy.sections.map((section, index) => (
               <section id={section.id} key={section.id} tabIndex={-1}>
                  <h2>{index + 1}. {section.title}</h2>
                  {section.body.split("\n\n").map((paragraph, i) => <p key={i}>{paragraph}</p>)}
                  {section.title === "Contact Us" && <a href="mailto:truthlens.dev@gmail.com">Email TruthLens</a>}
               </section>
            ))}
            <PolicyDocumentMetadata fields={[
               ["Version", policy.version],
               ["Status", policy.status === "DRAFT" ? "Draft" : policy.status],
               ["Effective date", policy.effective_date || "Not yet adopted"],
            ]} />
         </article>
      </PolicyDocumentLayout>
   );
}
