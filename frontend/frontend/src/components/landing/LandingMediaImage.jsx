import { useState } from "react";
import { resolveApiEndpoint } from "../../utils/api";
import { useLandingPageImage } from "../../hooks/useLandingPageImage";
import { SLOT_RATIOS } from "./landingPageMedia";
import LandingMediaState from "./LandingMediaState";

export function LandingMediaFrame({ slot, tone = "neutral", children }) {
   const [width, height] = SLOT_RATIOS[slot];
   return (
      <div className={"landing-media-frame landing-media-frame--" + tone}
         style={{ aspectRatio: width + " / " + height }}>
         {children}
      </div>
   );
}

function LoadedImage({ src, media, onError, ...props }) {
   const [ready, setReady] = useState(false);
   return (
      <>
         <img {...props} src={src} alt={media.alt} width={media.width} height={media.height}
            className={"landing-media-frame__image" + (ready ? " is-ready" : "")}
            decoding="async"
            onLoad={() => setReady(true)}
            onError={onError} />
         {!ready && <LandingMediaState />}
      </>
   );
}

function DraftImage({ slot, media, tone }) {
   const { url, loading, error, retry } = useLandingPageImage(
      resolveApiEndpoint("MANAGEMENT_LANDING_PAGE_VARIANT", slot, media.id, media.width),
   );
   const [failedUrl, setFailedUrl] = useState(null);
   const failed = Boolean(error || (url && failedUrl === url));
   return (
      <LandingMediaFrame slot={slot} tone={tone}>
         {failed ? <LandingMediaState failed onRetry={retry} />
            : loading || !url ? <LandingMediaState />
            : <LoadedImage key={url} src={url} media={media} onError={() => setFailedUrl(url)} />}
      </LandingMediaFrame>
   );
}

function PublicImage({ slot, media, version, fallback, tone }) {
   const [failed, setFailed] = useState(false);
   if (failed) return fallback || (
      <LandingMediaFrame slot={slot} tone={tone}><LandingMediaState failed /></LandingMediaFrame>
   );
   return (
      <LandingMediaFrame slot={slot} tone={tone}>
         <LoadedImage
            src={resolveApiEndpoint("PUBLIC_LANDING_PAGE_MEDIA", version, slot, media.width)}
            srcSet={media.variants.map(({ width }) =>
               resolveApiEndpoint("PUBLIC_LANDING_PAGE_MEDIA", version, slot, width) + " " + width + "w").join(", ")}
            sizes="(max-width: 900px) 90vw, 560px"
            media={media}
            loading={slot === "hero" ? "eager" : "lazy"}
            onError={() => setFailed(true)}
         />
      </LandingMediaFrame>
   );
}

export default function LandingMediaImage({ slot, media, version, draft = false, tone = "neutral", fallback = null }) {
   if (!media) return fallback;
   return draft
      ? <DraftImage key={media.id} slot={slot} media={media} tone={tone} />
      : <PublicImage key={version + ":" + media.id} slot={slot} media={media} version={version} fallback={fallback} tone={tone} />;
}
