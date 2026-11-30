import { useId } from "react";
import { Link } from "react-router-dom";
import { agreementFor, agreementMatches, documentPath } from "../../utils/legalPolicyPreview";
import "./LegalPolicy.css";

export default function LegalAgreementCheckbox({ documents, agreement, onChange, disabled = false }) {
   const id = useId();
   return (
      <div className="legal-agreement">
         <input id={id} type="checkbox" checked={agreementMatches(agreement, documents)}
            onChange={(event) => onChange(event.target.checked ? agreementFor(documents) : null)}
            disabled={disabled || !documents} aria-labelledby={id + "-label"} />
         <div id={id + "-label"}>
            <label htmlFor={id}>I have read and acknowledge the </label>
            <Link to={documentPath("terms", documents?.terms)} target="_blank" rel="noopener noreferrer">Terms of Use</Link>
            {" and "}
            <Link to={documentPath("privacy", documents?.privacy)} target="_blank" rel="noopener noreferrer">Privacy Policy</Link>.
         </div>
      </div>
   );
}
