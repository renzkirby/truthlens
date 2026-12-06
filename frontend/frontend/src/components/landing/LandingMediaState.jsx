import { Image, LoaderCircle, AlertCircle, RefreshCw } from "lucide-react";
import "./LandingMediaImage.css";

export default function LandingMediaState({ failed = false, onRetry, disabled = false, message }) {
   return (
      <div className={"landing-media-state" + (failed ? " landing-media-state--error" : " landing-media-state--loading")}
         role={failed ? "alert" : "status"}>
         {failed ? <AlertCircle size={28} aria-hidden="true" /> : <Image size={32} strokeWidth={1.5} aria-hidden="true" />}
         <span className="landing-media-state__label">
            {!failed && <LoaderCircle className="landing-media-state__spinner" size={16} aria-hidden="true" />}
            {message || (failed ? "Image unavailable" : "Loading image…")}
         </span>
         {failed && onRetry && (
            <button type="button" className="landing-media-state__retry" onClick={onRetry} disabled={disabled}>
               <RefreshCw size={15} aria-hidden="true" /> Try again
            </button>
         )}
      </div>
   );
}
