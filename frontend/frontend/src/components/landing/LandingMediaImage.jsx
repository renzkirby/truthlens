import { useState } from "react";
import { resolveApiEndpoint } from "../../utils/api";
import { useLandingPageImage } from "../../hooks/useLandingPageImage";

function DraftImage({ slot, media, fallback }) {
   const { url, loading, error } = useLandingPageImage(
      resolveApiEndpoint("MANAGEMENT_LANDING_PAGE_VARIANT", slot, media.id, media.width),
   );
   const [failed, setFailed] = useState(false);
   if (error || failed) return fallback;
   if (loading) return <div className="landing-media-placeholder" role="status">Loading image…</div>;
   return <img src={url} alt={media.alt} width={media.width} height={media.height} onError={() => setFailed(true)} />;
}

function PublicImage({ slot, media, version, fallback }) {
   const [failed, setFailed] = useState(false);
   if (failed) return fallback;
   return (
      <img
         src={resolveApiEndpoint("PUBLIC_LANDING_PAGE_MEDIA", version, slot, media.width)}
         srcSet={media.variants.map(({ width }) =>
            resolveApiEndpoint("PUBLIC_LANDING_PAGE_MEDIA", version, slot, width) + " " + width + "w").join(", ")}
         sizes="(max-width: 900px) 90vw, 560px"
         alt={media.alt}
         width={media.width}
         height={media.height}
         loading={slot === "hero" ? "eager" : "lazy"}
         decoding="async"
         onError={() => setFailed(true)}
      />
   );
}

export default function LandingMediaImage({ slot, media, version, draft = false, fallback = null }) {
   if (!media) return fallback;
   return draft
      ? <DraftImage key={media.id} slot={slot} media={media} fallback={fallback} />
      : <PublicImage key={version + ":" + media.id} slot={slot} media={media} version={version} fallback={fallback} />;
}
