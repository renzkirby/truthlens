import { Link } from "react-router-dom";
import { LEGAL_PREVIEW_ENABLED, documentPath } from "../../utils/legalPolicyPreview";
import "./LegalPolicy.css";

export default function LegalPolicyLinks({ documents, newTab = false }) {
   if (!LEGAL_PREVIEW_ENABLED) return null;
   const props = newTab ? { target: "_blank", rel: "noopener noreferrer" } : {};
   return (
      <span className="legal-policy-links">
         <Link to={documentPath("terms", documents?.terms)} {...props}>Terms of Use</Link>
         <span aria-hidden="true">·</span>
         <Link to={documentPath("privacy", documents?.privacy)} {...props}>Privacy Policy</Link>
      </span>
   );
}
