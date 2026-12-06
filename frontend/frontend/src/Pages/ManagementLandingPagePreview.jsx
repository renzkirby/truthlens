import { Link, useSearchParams } from "react-router-dom";
import { LandingPageContent } from "./LandingPage";
import { ManagementRequestState } from "../components/management/ManagementUi";
import { useManagementRequest } from "../hooks/useManagementRequest";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { resolveApiEndpoint } from "../utils/api";
import { readLandingPageManagement } from "../components/landing/landingPageContent";
import "../components/public/PublicShell.css";
import "./ManagementLandingPage.css";

export default function ManagementLandingPagePreview() {
   useDocumentTitle("Landing Page draft preview — TruthLens");
   const [params] = useSearchParams();
   const request = useManagementRequest(resolveApiEndpoint("MANAGEMENT_LANDING_PAGE"));
   const payload = readLandingPageManagement(request.data);
   const expectedGeneration = params.get("generation");
   const stale = payload && expectedGeneration !== String(payload.generation);
   const error = request.error || (!request.loading && !payload ? "The saved draft could not be loaded." : "");

   const preventNavigation = (event) => {
      const anchor = event.target.closest?.("a[href]");
      if (anchor && !anchor.getAttribute("href")?.startsWith("#")) event.preventDefault();
   };

   return (
      <div className="public-shell landing-content-preview">
         <header className="landing-content-preview__bar">
            <div>
               <strong>Draft preview</strong>
               <span>This content is not public. Resize the browser to inspect the responsive layout.</span>
            </div>
            <Link to="/management/content/landing-page">Back to content editor</Link>
         </header>
         <main className="public-shell__main" onClickCapture={preventNavigation} onAuxClickCapture={preventNavigation}>
            <ManagementRequestState loading={request.loading} error={error} onRetry={request.retry}>
               {stale ? (
                  <div className="landing-content-preview__notice" role="alert">
                     This draft changed since you opened the preview. Return to the editor to review the latest saved version.
                  </div>
               ) : payload ? <LandingPageContent content={payload.draft} /> : null}
            </ManagementRequestState>
         </main>
      </div>
   );
}
