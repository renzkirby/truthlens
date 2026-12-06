import { useId, useRef, useState } from "react";
import Button from "../ui/Button";
import Textarea from "../ui/Textarea";
import Icons from "../Icons";
import { ManagementFormDialog, ManagementFeedback } from "../management/ManagementUi";
import LandingMediaImage from "./LandingMediaImage";
import LandingMediaState from "./LandingMediaState";
import { useLandingPageImage } from "../../hooks/useLandingPageImage";
import { resolveApiEndpoint } from "../../utils/api";
import { DEFAULT_CROP, SLOT_RATIOS, MAX_IMAGE_BYTES, MAX_ZOOM, cropGeometry, normalizedSourceSize, cropTravel, cropCenterForTravel } from "./landingPageMedia";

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
                  <LandingMediaImage slot={slot} media={media} draft />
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

function CropRange({ label, value, min = 0, max = 1, step = 0.005, valueLabel, disabled, onChange, nudge }) {
   const id = useId();
   return (
      <div className="landing-media-editor__range">
         <label htmlFor={id}>
            <span>{label}</span>
            <strong>{valueLabel}</strong>
         </label>
         <div className="landing-media-editor__range-row">
            {nudge && <Button variant="secondary" density="compact" className="landing-media-editor__nudge"
               aria-label="Zoom out" disabled={disabled || value <= min} onClick={() => nudge(-1)}>−</Button>}
            <input id={id} type="range" min={min} max={max} step={step} value={value}
               disabled={disabled} aria-valuetext={valueLabel}
               style={{ "--crop-range-progress": ((value - min) / (max - min) * 100) + "%" }}
               onChange={(event) => onChange(Number(event.target.value))} />
            {nudge && <Button variant="secondary" density="compact" className="landing-media-editor__nudge"
               aria-label="Zoom in" disabled={disabled || value >= max} onClick={() => nudge(1)}>+</Button>}
         </div>
      </div>
   );
}

export function LandingCropDialog({ slot, media, mode, busy, conflict, requestError, onApply, onClose }) {
   const [file, setFile] = useState(null);
   const [alt, setAlt] = useState(mode === "edit" ? media.alt : "");
   const [crop, setCrop] = useState(mode === "edit" ? {
      center_x: media.crop.center_x, center_y: media.crop.center_y, zoom: media.crop.zoom,
   } : { ...DEFAULT_CROP });
   const [imageInfo, setImageInfo] = useState(null);
   const [failedUrl, setFailedUrl] = useState(null);
   const [error, setError] = useState("");
   const pointer = useRef(null);
   const fileInput = useRef(null);
   const endpoint = mode === "edit" && !file
      ? resolveApiEndpoint("MANAGEMENT_LANDING_PAGE_ORIGINAL", slot, media.id) : null;
   const { url, loading, error: loadError, retry } = useLandingPageImage(endpoint, file);
   const sourceFailed = Boolean(loadError || (url && failedUrl === url));
   const sourceLoading = !sourceFailed && (loading || Boolean(url && imageInfo?.url !== url));
   const [rw, rh] = SLOT_RATIOS[slot];
   const size = imageInfo?.url === url && imageInfo?.width && imageInfo?.height
      ? normalizedSourceSize(imageInfo.width, imageInfo.height) : null;
   const geometry = size ? cropGeometry(slot, size.width, size.height, crop) : null;
   const altText = alt.trim().replace(/\s+/gu, " ");
   const imageError = size && (Math.min(imageInfo.width, imageInfo.height) < 64
      || Math.max(imageInfo.width, imageInfo.height) > 8192
      || imageInfo.width * imageInfo.height > 32000000)
      ? "Use an image with both dimensions at least 64 pixels, at most 8192 pixels on each side, and at most 32 megapixels." : "";
   const blocked = busy || conflict || !geometry || sourceLoading || sourceFailed || Boolean(imageError || error)
      || !altText || [...altText].length > 500;
   const controlsDisabled = busy || conflict || !geometry || sourceLoading || sourceFailed || Boolean(imageError);
   const [horizontal, vertical] = geometry ? [
      cropTravel(size.width, geometry.width, geometry.left),
      cropTravel(size.height, geometry.height, geometry.top),
   ] : [{ available: false, value: 0.5 }, { available: false, value: 0.5 }];

   function changeZoom(zoom) {
      if (controlsDisabled) return;
      const next = { center_x: geometry.center_x, center_y: geometry.center_y,
         zoom: Math.max(1, Math.min(MAX_ZOOM, Math.round(zoom * 100) / 100)) };
      const bounds = cropGeometry(slot, size.width, size.height, next);
      if (bounds) setCrop({ ...next, center_x: bounds.center_x, center_y: bounds.center_y });
   }

   function changePosition(axis, value) {
      if (controlsDisabled) return;
      const next = {
         ...crop, center_x: geometry.center_x, center_y: geometry.center_y,
         ["center_" + axis]: axis === "x"
            ? cropCenterForTravel(size.width, geometry.width, value)
            : cropCenterForTravel(size.height, geometry.height, value),
      };
      setCrop(next);
   }

   function chooseFile(next) {
      if (!next || busy || conflict) return;
      if (next.size > MAX_IMAGE_BYTES || !next.size || (next.type && !["image/jpeg", "image/png", "image/webp"].includes(next.type))) {
         setError("Choose a JPEG, PNG, or WebP image no larger than 10 MiB.");
         return;
      }
      setError("");
      setImageInfo(null);
      setFailedUrl(null);
      setFile(next);
      setCrop({ ...DEFAULT_CROP });
      setAlt("");
   }

   function startDrag(event) {
      if (controlsDisabled || event.button !== 0 || pointer.current) return;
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
      if (!drag || drag.id !== event.pointerId || controlsDisabled || !size) return;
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
         description="Position your image, review the crop, and apply it to the private draft."
         className="landing-media-editor__modal"
         processing={busy} onClose={onClose}
         footer={
            <div className="landing-media-editor__footer">
               <span className="landing-media-editor__detail">Public content changes only when you publish.</span>
               <div className="landing-content-editor__buttons landing-media-editor__dialog-actions">
                  <Button variant="secondary" disabled={busy} onClick={onClose}>Cancel</Button>
                  <Button disabled={blocked} loading={busy} loadingLabel="Saving image…" onClick={() => onApply({
                     file, alt: altText,
                     crop: { center_x: geometry.center_x, center_y: geometry.center_y, zoom: crop.zoom },
                  })}>Apply crop to draft</Button>
               </div>
            </div>
         }>
         <div className="landing-media-editor__dialog">
            <input ref={fileInput} type="file" accept="image/jpeg,image/png,image/webp" hidden
               disabled={busy || conflict}
               onChange={(event) => { chooseFile(event.target.files?.[0]); event.target.value = ""; }} />
            <div className="landing-media-editor__source"
               onDragOver={(event) => { event.preventDefault(); event.dataTransfer.dropEffect = busy || conflict ? "none" : "copy"; }}
               onDrop={(event) => { event.preventDefault(); chooseFile(event.dataTransfer.files?.[0]); }}>
               <div className="landing-media-editor__source-icon"><Icons name="image" size={24} /></div>
               <div className="landing-media-editor__source-copy">
                  <strong>{file ? file.name : mode === "edit" ? "Current image" : "Choose an image"}</strong>
                  <span className="landing-media-editor__detail">
                     {sourceFailed ? "Source unavailable" : sourceLoading ? "Loading image…" : imageInfo?.url === url && size
                        ? (file ? "Selected image" : "Existing source loaded") + " · " + imageInfo.width + " × " + imageInfo.height + " px"
                        : "JPEG, PNG or WebP · Up to 10 MiB"}
                  </span>
               </div>
               <Button variant="secondary" disabled={busy || conflict}
                  leadingIcon={<Icons name="upload" size={16} />}
                  onClick={() => fileInput.current?.click()}>
                  {file || mode === "edit" ? "Replace image" : "Browse images"}
               </Button>
            </div>
            <ManagementFeedback tone="error">{error || imageError || requestError}</ManagementFeedback>
            <div className="landing-media-editor__workspace">
               <div className="landing-media-editor__canvas">
                  {url || sourceLoading || sourceFailed ? (
                     <div className="landing-media-editor__crop-frame" style={{ aspectRatio: rw + " / " + rh, "--crop-ratio": rw / rh }}
                        onPointerDown={startDrag} onPointerMove={moveDrag} onPointerUp={stopDrag}
                        onPointerCancel={stopDrag} onLostPointerCapture={stopDrag}>
                        {url && !sourceFailed && <img key={url} src={url} alt="" draggable={false} onLoad={(event) => {
                           setImageInfo({ url, width: event.currentTarget.naturalWidth, height: event.currentTarget.naturalHeight });
                        }} onError={() => setFailedUrl(url)}
                           style={geometry ? {
                              width: 100 * size.width / geometry.width + "%",
                              height: 100 * size.height / geometry.height + "%",
                              left: -100 * geometry.left / geometry.width + "%",
                              top: -100 * geometry.top / geometry.height + "%",
                           } : { width: "100%", height: "100%", objectFit: "contain", opacity: 0 }} />}
                        {sourceFailed ? <LandingMediaState failed onRetry={retry} disabled={busy || conflict}
                           message="Could not load source image" /> : sourceLoading ? <LandingMediaState />
                           : geometry && <div aria-hidden="true" className="landing-media-editor__crop-grid" />}
                     </div>
                  ) : (
                     <div className="landing-media-editor__dropzone"
                        style={{ aspectRatio: rw + " / " + rh, "--crop-ratio": rw / rh }}
                        onDragOver={(event) => { event.preventDefault(); event.dataTransfer.dropEffect = busy || conflict ? "none" : "copy"; }}
                        onDrop={(event) => { event.preventDefault(); chooseFile(event.dataTransfer.files?.[0]); }}>
                        <Icons name="image" size={32} />
                        <strong>Drag and drop an image here</strong>
                        <Button variant="secondary" disabled={busy || conflict} onClick={() => fileInput.current?.click()}>Browse images</Button>
                     </div>
                  )}
                  <div className="landing-media-editor__canvas-caption">
                     <span>{geometry ? "Drag to reposition" : "Image preview"} · {slot === "hero" ? "16:10" : "16:9"}</span>
                     {geometry && <span>{geometry.width} × {geometry.height} px</span>}
                  </div>
               </div>
               <div className="landing-media-editor__controls">
                  <h3>Crop adjustments</h3>
                  <CropRange label="Zoom" value={crop.zoom} min={1} max={MAX_ZOOM} step={0.05}
                     valueLabel={crop.zoom.toFixed(2) + "×"} disabled={controlsDisabled}
                     onChange={changeZoom} nudge={(direction) => changeZoom(crop.zoom + direction * 0.1)} />
                  <CropRange label="Horizontal position" value={horizontal.value}
                     valueLabel={horizontal.available ? Math.round(horizontal.value * 100) + "%" : "Centered"}
                     disabled={controlsDisabled || !horizontal.available} onChange={(value) => changePosition("x", value)} />
                  <CropRange label="Vertical position" value={vertical.value}
                     valueLabel={vertical.available ? Math.round(vertical.value * 100) + "%" : "Centered"}
                     disabled={controlsDisabled || !vertical.available} onChange={(value) => changePosition("y", value)} />
                  <Button variant="secondary" density="compact" disabled={controlsDisabled}
                     leadingIcon={<Icons name="refresh-cw" size={16} />} onClick={() => setCrop({ ...DEFAULT_CROP })}>Reset crop</Button>
                  {geometry && geometry.width < 960 && <p className="landing-media-editor__warning">Low-resolution crop. Zoom out or use a sharper image for larger screens.</p>}
                  <label className="landing-media-editor__file-label landing-media-editor__alt">
                     <span>Image description (alternative text)</span>
                     <Textarea rows={2} value={alt} disabled={busy || conflict} onChange={(event) => setAlt(event.target.value)}
                        placeholder="Describe the meaningful content of the image for screen readers." />
                     <small>{[...altText].length} / 500 characters</small>
                  </label>
               </div>
            </div>
         </div>
      </ManagementFormDialog>
   );
}
