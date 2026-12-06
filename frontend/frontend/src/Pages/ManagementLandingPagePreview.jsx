import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { LandingPageContent } from "./LandingPage";
import { ManagementRequestState } from "../components/management/ManagementUi";
import { useManagementRequest } from "../hooks/useManagementRequest";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { resolveApiEndpoint } from "../utils/api";
import { readLandingPageManagement } from "../components/landing/landingPageContent";
import "../components/public/PublicShell.css";
import "./ManagementLandingPage.css";

const EDITOR_PATH = "/management/content/landing-page";

function SavedDraftFrame({ generation }) {
   const request = useManagementRequest(resolveApiEndpoint("MANAGEMENT_LANDING_PAGE"));
   const payload = readLandingPageManagement(request.data);
   const stale = payload && generation !== String(payload.generation);
   const error = request.error || (!request.loading && !payload ? "The saved draft could not be loaded." : "");

   const preventNavigation = (event) => {
      const anchor = event.target.closest?.("a[href]");
      if (anchor && !anchor.getAttribute("href")?.startsWith("#")) event.preventDefault();
   };

   return (
      <div className="public-shell landing-content-preview">
         <main className="public-shell__main" onClickCapture={preventNavigation} onAuxClickCapture={preventNavigation}>
            <ManagementRequestState loading={request.loading} error={error} onRetry={request.retry}>
               {stale ? (
                  <div className="landing-content-preview__notice" role="alert">
                     This draft changed since you opened the preview. Return to the editor to review the latest saved version.
                  </div>
               ) : payload ? <LandingPageContent content={payload.draft} media={payload.draft_media} draft /> : null}
            </ManagementRequestState>
         </main>
      </div>
   );
}

export default function ManagementLandingPagePreview() {
   useDocumentTitle("Landing Page draft preview — TruthLens");
   const [params] = useSearchParams();
   const [viewport, setViewport] = useState("desktop");
   const generation = params.get("generation") || "";
   if (params.get("frame") === "1") return <SavedDraftFrame generation={generation} />;

   // The same-origin, protected frame has its own actual viewport, so the
   // public renderer's responsive media queries run at the selected width.
   const frameQuery = new URLSearchParams({ generation, frame: "1" });

   return (
      <div className="landing-content-preview landing-content-preview__shell">
         <header className="landing-content-preview__bar">
            <div>
               <strong>Draft preview</strong>
               <span>Private saved draft · {viewport === "mobile" ? "390px mobile viewport (or available width)" : "Available desktop viewport"}</span>
            </div>
            <div className="landing-content-preview__controls" role="group" aria-label="Preview viewport">
               {["desktop", "mobile"].map((mode) => (
                  <button key={mode} type="button" aria-pressed={viewport === mode} onClick={() => setViewport(mode)}>
                     {mode === "desktop" ? "Desktop" : "Mobile"}
                  </button>
               ))}
            </div>
            <Link to={EDITOR_PATH}>Back to content editor</Link>
         </header>
         <div className={"landing-content-preview__stage landing-content-preview__stage--" + viewport}>
            <iframe title="Private Landing Page draft" className={"landing-content-preview__frame landing-content-preview__frame--" + viewport}
               src={EDITOR_PATH + "/preview?" + frameQuery.toString()} />
         </div>
      </div>
   );
}
