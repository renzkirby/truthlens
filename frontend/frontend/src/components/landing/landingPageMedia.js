export const MEDIA_SLOTS = ["hero", "showcase"];
export const SLOT_RATIOS = { hero: [8, 5], showcase: [16, 9] };
export const EMPTY_MEDIA = { hero: null, showcase: null };
export const DEFAULT_CROP = { center_x: 0.5, center_y: 0.5, zoom: 1 };
export const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
export const MAX_ZOOM = 8;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const positiveInt = (value) => Number.isInteger(value) && value > 0;
const bounded = (value, min, max) => Number.isFinite(value) && value >= min && value <= max;
const clamp = (value, min, max) => Math.max(min, Math.min(max, value));

export function cropGeometry(slot, width, height, crop) {
   const [rw, rh] = SLOT_RATIOS[slot];
   const units = Math.max(1, Math.floor(Math.min(width / rw, height / rh) / crop.zoom));
   const cropWidth = units * rw;
   const cropHeight = units * rh;
   if (cropWidth > width || cropHeight > height) return null;
   const left = clamp(Math.round(crop.center_x * width - cropWidth / 2), 0, width - cropWidth);
   const top = clamp(Math.round(crop.center_y * height - cropHeight / 2), 0, height - cropHeight);
   return {
      width: cropWidth, height: cropHeight, left, top,
      center_x: (left + cropWidth / 2) / width,
      center_y: (top + cropHeight / 2) / height,
   };
}

export function normalizedSourceSize(width, height) {
   const scale = Math.min(1, 4096 / Math.max(width, height));
   return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

export function readLandingPageMedia(value, draft = false) {
   if (!value || typeof value !== "object" || Array.isArray(value)) return null;
   const output = {};
   for (const slot of MEDIA_SLOTS) {
      const item = value[slot];
      if (item === null) {
         output[slot] = null;
         continue;
      }
      if (!item || typeof item.id !== "string" || !UUID.test(item.id) || typeof item.alt !== "string" || !item.alt.trim()
          || !positiveInt(item.width) || !positiveInt(item.height) || !Array.isArray(item.variants)
          || !item.variants.length || item.variants.length > 3) return null;
      const [rw, rh] = SLOT_RATIOS[slot];
      let previous = 0;
      for (const variant of item.variants) {
         if (!positiveInt(variant?.width) || variant.width <= previous || variant.width > 1600
             || variant.height !== Math.floor(variant.width * rh / rw)) return null;
         previous = variant.width;
      }
      if (previous !== item.width || item.height !== Math.floor(item.width * rh / rw)) return null;
      if (draft && (!positiveInt(item.source_width) || !positiveInt(item.source_height)
         || !bounded(item.crop?.center_x, 0, 1) || !bounded(item.crop?.center_y, 0, 1)
         || !bounded(item.crop?.zoom, 1, MAX_ZOOM))) return null;
      output[slot] = item;
   }
   return output;
}

/** Express position as travel within the actual crop bounds, not the entire source. */
export function cropTravel(sourceLength, cropLength, offset) {
   const travel = Math.max(0, sourceLength - cropLength);
   return { available: travel > 0, value: travel ? clamp(offset / travel, 0, 1) : 0.5 };
}

export function cropCenterForTravel(sourceLength, cropLength, value) {
   if (sourceLength <= 0) return 0.5;
   return (Math.max(0, sourceLength - cropLength) * clamp(value, 0, 1) + cropLength / 2) / sourceLength;
}
