import { useRef, useState } from "react";
import Button from "../ui/Button";
import Textarea from "../ui/Textarea";
import Icons from "../Icons";
import { ManagementFormDialog, ManagementFeedback } from "../management/ManagementUi";
import LandingMediaImage from "./LandingMediaImage";
import { useLandingPageImage } from "../../hooks/useLandingPageImage";
import { resolveApiEndpoint } from "../../utils/api";
import { DEFAULT_CROP, SLOT_RATIOS, MAX_IMAGE_BYTES, MAX_ZOOM, cropGeometry, normalizedSourceSize } from "./landingPageMedia";

export function LandingMediaPanel({ slot, media, pendingRemoval, disabled, busy, dirty, onOpen, onRemove, onUndoRemove }) {
   const [rw, rh] = SLOT_RATIOS[slot];
   return (
      <section className="landing-media-editor__panel" aria-label={slot === "hero" ? "Hero image" : "Showcase image"}>
         <div className="landing-content-editor__section-heading">
            <div>
               <h3>{slot === "hero" ? "Hero media" : "Showcase image"}</h3>
               <p>{slot === "hero" ? "Use a custom image or keep the built-in extension illustration." : "Upload an image for the optional Showcase section."}</p>
            </div>
         </div>
         {media && !pendingRemoval ? (
            <>
               <div className="landing-media-editor__thumbnail" style={{ aspectRatio: rw + " / " + rh }}>
                  <LandingMediaImage slot={slot} media={media} draft fallback={<p>Image unavailable</p>} />
               </div>
               <p className="landing-media-editor__detail">{media.alt} · {media.width} × {media.height} rendered pixels</p>
               {media.low_resolution && <p className="landing-media-editor__warning">This crop may appear blurry on larger screens.</p>}
            </>
         ) : (
            <div className="landing-media-editor__empty">
               <Icons name="image" size={25} />
               <strong>{pendingRemoval ? "Image will be removed when the draft is saved" : slot === "hero" ? "Built-in product illustration" : "No Showcase image"}</strong>
            </div>
         )}
         <div className="landing-content-editor__buttons">
            <Button variant="secondary" disabled={disabled || dirty} onClick={() => onOpen("upload")}>
               <Icons name="upload" size={16} /> {media && !pendingRemoval ? "Replace image" : "Upload image"}
            </Button>
            {media && !pendingRemoval && <>
               <Button variant="secondary" disabled={disabled || dirty} onClick={() => onOpen("edit")}>Adjust crop</Button>
               <Button variant="ghost" disabled={disabled} onClick={onRemove}>Remove image</Button>
            </>}
            {pendingRemoval && <Button variant="secondary" disabled={disabled} onClick={onUndoRemove}>Undo removal</Button>}
         </div>
         <p className="landing-media-editor__detail">
            {busy ? "Saving image to the private draft…" : dirty ? "Save or discard pending edits before uploading or adjusting an image." : "Image uploads and applied crops save directly to the private draft, not the public page."}
         </p>
      </section>
   );
}

export function LandingCropDialog({ slot, media, mode, busy, conflict, requestError, onApply, onClose }) {
   const [file, setFile] = useState(null);
   const [alt, setAlt] = useState(mode === "edit" ? media.alt : "");
   const [crop, setCrop] = useState(mode === "edit" ? {
      center_x: media.crop.center_x, center_y: media.crop.center_y, zoom: media.crop.zoom,
   } : { ...DEFAULT_CROP });
   const [imageInfo, setImageInfo] = useState(null);
   const [error, setError] = useState("");
   const pointer = useRef(null);
   const endpoint = mode === "edit" && !file
      ? resolveApiEndpoint("MANAGEMENT_LANDING_PAGE_ORIGINAL", slot, media.id) : null;
   const { url, loading, error: loadError } = useLandingPageImage(endpoint, file);
   const [rw, rh] = SLOT_RATIOS[slot];
   const size = imageInfo?.url === url && imageInfo?.width && imageInfo?.height
      ? normalizedSourceSize(imageInfo.width, imageInfo.height) : null;
   const geometry = size ? cropGeometry(slot, size.width, size.height, crop) : null;
   const altText = alt.trim().replace(/\s+/gu, " ");
   const imageError = size && (Math.min(imageInfo.width, imageInfo.height) < 64
      || Math.max(imageInfo.width, imageInfo.height) > 8192
      || imageInfo.width * imageInfo.height > 32000000)
      ? "Use an image with both dimensions at least 64 pixels, at most 8192 pixels on each side, and at most 32 megapixels." : "";
   const blocked = busy || conflict || !geometry || Boolean(imageError || error || loadError)
      || !altText || [...altText].length > 500;

   function chooseFile(next) {
      if (!next) return;
      if (next.size > MAX_IMAGE_BYTES || !next.size || (next.type && !["image/jpeg", "image/png", "image/webp"].includes(next.type))) {
         setError("Choose a JPEG, PNG, or WebP image no larger than 10 MiB.");
         return;
      }
      setError("");
      setImageInfo(null);
      setFile(next);
      setCrop({ ...DEFAULT_CROP });
      setAlt("");
   }

   function startDrag(event) {
      if (!geometry || busy || event.button !== 0 || pointer.current) return;
      const bounds = event.currentTarget.getBoundingClientRect();
      pointer.current = {
         id: event.pointerId, x: event.clientX, y: event.clientY,
         centerX: geometry.center_x, centerY: geometry.center_y,
         scaleX: geometry.width / size.width / bounds.width,
         scaleY: geometry.height / size.height / bounds.height,
      };
      event.currentTarget.setPointerCapture(event.pointerId);
   }

   function moveDrag(event) {
      const drag = pointer.current;
      if (!drag || drag.id !== event.pointerId || busy || !size) return;
      const next = {
         ...crop,
         center_x: Math.max(0, Math.min(1, drag.centerX - (event.clientX - drag.x) * drag.scaleX)),
         center_y: Math.max(0, Math.min(1, drag.centerY - (event.clientY - drag.y) * drag.scaleY)),
      };
      const bounds = cropGeometry(slot, size.width, size.height, next);
      if (bounds) setCrop({ ...next, center_x: bounds.center_x, center_y: bounds.center_y });
   }

   function stopDrag(event) {
      if (pointer.current?.id === event.pointerId) pointer.current = null;
   }

   return (
      <ManagementFormDialog open title={mode === "edit" ? "Adjust image crop" : "Upload and crop image"}
         description="Choose any supported image resolution. Drag to position the image or use the controls below, then save the crop to the private draft."
         processing={busy} onClose={onClose}>
         <div className="landing-media-editor__dialog">
            <label className="landing-media-editor__file-label">
               <span>{file ? "Choose a different image" : mode === "edit" ? "Replace source image (optional)" : "Choose image"}</span>
               <input type="file" accept="image/jpeg,image/png,image/webp" disabled={busy || conflict}
                  onChange={(event) => { chooseFile(event.target.files?.[0]); event.target.value = ""; }} />
               <small>JPEG, PNG or WebP · Up to 10 MiB</small>
            </label>
            {loading && <p role="status">Loading image…</p>}
            <ManagementFeedback tone="error">{error || loadError || imageError || requestError}</ManagementFeedback>
            {url && (
               <>
                  <div className="landing-media-editor__crop-frame" style={{ aspectRatio: rw + " / " + rh }}
                     onPointerDown={startDrag} onPointerMove={moveDrag} onPointerUp={stopDrag}
                     onPointerCancel={stopDrag} onLostPointerCapture={stopDrag}>
                     <img src={url} alt="" draggable={false} onLoad={(event) => {
                        setImageInfo({ url, width: event.currentTarget.naturalWidth, height: event.currentTarget.naturalHeight });
                     }} onError={() => setError("The selected file could not be decoded as an image.")}
                        style={geometry ? {
                           width: 100 * size.width / geometry.width + "%",
                           height: 100 * size.height / geometry.height + "%",
                           left: -100 * geometry.left / geometry.width + "%",
                           top: -100 * geometry.top / geometry.height + "%",
                        } : { width: "100%", height: "100%", objectFit: "contain" }} />
                     {geometry && <div aria-hidden="true" className="landing-media-editor__crop-grid" />}
                  </div>
                  <p className="landing-media-editor__detail">Drag the image to reposition it. The preview frame matches the section's display shape.</p>
                  <label className="landing-media-editor__range">
                     <span>Zoom <strong>{crop.zoom.toFixed(2)}×</strong></span>
                     <input type="range" min="1" max={MAX_ZOOM} step=".05" value={crop.zoom} disabled={busy || !geometry}
                        onChange={(event) => setCrop((current) => ({ ...current, zoom: Number(event.target.value) }))} />
                  </label>
                  {["x", "y"].map((axis) => (
                     <label className="landing-media-editor__range" key={axis}>
                        <span>{axis === "x" ? "Horizontal position" : "Vertical position"}</span>
                        <input type="range" min="0" max="1" step=".005" disabled={busy || !geometry}
                           value={crop["center_" + axis]}
                           onChange={(event) => setCrop((current) => ({ ...current, ["center_" + axis]: Number(event.target.value) }))} />
                     </label>
                  ))}
                  <div className="landing-content-editor__section-heading">
                     <Button variant="secondary" density="compact" disabled={busy} onClick={() => setCrop({ ...DEFAULT_CROP })}>Reset crop</Button>
                     {geometry && <span className="landing-media-editor__detail">Crop: {geometry.width} × {geometry.height} px</span>}
                  </div>
                  {geometry && geometry.width < 960 && <p className="landing-media-editor__warning">Low-resolution crop. It may appear blurry on larger screens; zoom out or use a sharper image.</p>}
               </>
            )}
            <label className="landing-media-editor__file-label">
               <span>Image description (alternative text)</span>
               <Textarea rows={3} value={alt} disabled={busy || conflict} onChange={(event) => setAlt(event.target.value)}
                  placeholder="Describe the meaningful content of the image for screen readers." />
               <small>{[...altText].length} / 500 characters</small>
            </label>
            <div className="landing-content-editor__buttons landing-media-editor__dialog-actions">
               <Button variant="secondary" disabled={busy} onClick={onClose}>Cancel</Button>
               <Button disabled={blocked} loading={busy} loadingLabel="Saving image…" onClick={() => onApply({
                  file, alt: altText,
                  crop: { center_x: geometry.center_x, center_y: geometry.center_y, zoom: crop.zoom },
               })}>Apply crop to draft</Button>
            </div>
         </div>
      </ManagementFormDialog>
   );
}
