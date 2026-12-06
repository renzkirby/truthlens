import { LANDING_PAGE_DEFAULTS } from "./landingPageDefaults.js";
import { readLandingPageMedia } from "./landingPageMedia.js";

export const LANDING_PAGE_SCHEMA_VERSION = 2;
export const LANDING_PAGE_SECTIONS = [
   ["hero", "Hero"],
   ["features", "Features"],
   ["showcase", "Showcase"],
   ["how_it_works", "How it works"],
   ["trust", "Trust & transparency"],
   ["mission", "Mission / About"],
   ["final_cta", "Final call to action"],
];

const FIELD_LABELS = {
   badge: "Badge",
   enabled: "Show Showcase on the Landing Page",
   image_position: "Image position",
   label: "Section label",
   title: "Heading",
   highlight: "Highlighted heading",
   description: "Description",
   lead: "Lead paragraph",
   principle: "Principle statement",
   primary_cta: "Primary button label",
   secondary_cta: "Secondary button label",
   partners_cta: "Partners button label",
   apply_cta: "Partner application button label",
   note_title: "Floating note heading",
   note_description: "Floating note description",
   note: "Supporting note",
   statement: "Mission statement introduction",
   statement_highlight: "Mission statement highlight",
   capabilities: "Capability",
   tags: "Tag",
};

export function landingPageFieldLabel(key) {
   return FIELD_LABELS[key] || key.replaceAll("_", " ");
}

export function landingPageFieldLimit(path) {
   const field = path.split(".").at(-1);
   if (["description", "lead", "principle"].includes(field)) return 800;
   if (field.endsWith("_cta") || ["label", "badge"].includes(field) || field.includes("[")) return 80;
   return 180;
}

export function landingPageFieldPath(path) {
   return path.reduce((result, part) => typeof part === "number"
      ? result + "[" + part + "]" : result + "." + part, "content");
}

function normalizeText(value) {
   return value.trim().replace(/\s+/gu, " ");
}

function visit(value, template, path, errors) {
   const name = landingPageFieldPath(path);
   if (Array.isArray(template)) {
      if (!Array.isArray(value) || value.length !== template.length) {
         errors[name] = "The content structure is not supported.";
         return null;
      }
      return template.map((item, index) => visit(value[index], item, [...path, index], errors));
   }
   if (template && typeof template === "object") {
      if (!value || typeof value !== "object" || Array.isArray(value)
         || Object.keys(value).length !== Object.keys(template).length
         || Object.keys(template).some((key) => !Object.hasOwn(value, key))) {
         errors[name] = "The content structure is not supported.";
         return null;
      }
      return Object.fromEntries(Object.entries(template).map(([key, item]) => [
         key, visit(value[key], item, [...path, key], errors),
      ]));
   }
   if (typeof template === "boolean") {
      if (typeof value !== "boolean") errors[name] = "Choose whether to show this section.";
      return value;
   }
   if (name === "content.showcase.image_position") {
      if (!["LEFT", "RIGHT"].includes(value)) errors[name] = "Choose left or right.";
      return value;
   }
   const limit = landingPageFieldLimit(name);
   if (typeof value !== "string") {
      errors[name] = "Enter plain text.";
      return null;
   }
   const text = normalizeText(value);
   if (!text || [...text].length > limit || [...text].some((character) => {
      const code = character.codePointAt(0);
      return code < 32 || (code >= 0xD800 && code <= 0xDFFF);
   })) {
      errors[name] = "Enter text between 1 and " + limit + " characters.";
   }
   return text;
}

export function validateLandingPageDraft(content) {
   const errors = {};
   const normalized = visit(content, LANDING_PAGE_DEFAULTS, [], errors);
   return { content: normalized, errors, valid: Object.keys(errors).length === 0 };
}

export function readLandingPageContent(payload) {
   if (payload?.schema_version !== LANDING_PAGE_SCHEMA_VERSION) return null;
   const result = validateLandingPageDraft(payload.content);
   return result.valid ? result.content : null;
}

export function readLandingPageManagement(payload) {
   if (!Number.isInteger(payload?.generation) || payload.generation < 0
       || payload.schema_version !== LANDING_PAGE_SCHEMA_VERSION
       || !Number.isInteger(payload.published?.version) || payload.published.version < 0
       || typeof payload.has_unpublished_changes !== "boolean") return null;
   const draft = validateLandingPageDraft(payload.draft);
   const published = readLandingPageContent(payload.published);
   const draftMedia = readLandingPageMedia(payload.draft_media, true);
   const publishedMedia = readLandingPageMedia(payload.published?.media);
   if (!draft.valid || !published || !draftMedia || !publishedMedia) return null;
   return { ...payload, draft: draft.content, draft_media: draftMedia,
      published: { ...payload.published, content: published, media: publishedMedia } };
}

export function replaceLandingPageField(content, path, value) {
   if (!path.length) return value;
   const [key, ...rest] = path;
   const clone = Array.isArray(content) ? [...content] : { ...content };
   clone[key] = replaceLandingPageField(content[key], rest, value);
   return clone;
}

export function landingPageContentMatches(left, right) {
   return JSON.stringify(left) === JSON.stringify(right);
}

/** Restore built-in defaults without modifying the saved draft or default template. */
export function restoreLandingPageDefaults(content, section = null) {
   if (section === null) return structuredClone(LANDING_PAGE_DEFAULTS);
   if (!LANDING_PAGE_SECTIONS.some(([key]) => key === section)) {
      throw new RangeError("Unknown Landing Page section.");
   }
   return {
      ...content,
      [section]: structuredClone(LANDING_PAGE_DEFAULTS[section]),
   };
}
