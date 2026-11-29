export const LEGAL_PREVIEW_ENABLED = import.meta.env?.DEV === true && import.meta.env?.VITE_LEGAL_POLICY_PREVIEW === "1";
const paths = Object.freeze({ terms: "/terms-of-use", privacy: "/privacy-policy" });

export function agreementFor(documents) {
   if (!documents || !["terms", "privacy"].every((key) =>
      typeof documents[key]?.version === "string" && /^[a-f0-9]{64}$/.test(documents[key]?.digest || ""))) return null;
   return { accepted: true, documents: Object.fromEntries(["terms", "privacy"].map((key) =>
      [key, { version: documents[key].version, digest: documents[key].digest }])) };
}

export function agreementMatches(agreement, documents) {
   const expected = agreementFor(documents);
   return Boolean(expected && agreement?.accepted === true &&
      ["terms", "privacy"].every((key) => agreement.documents?.[key]?.version === expected.documents[key].version &&
         agreement.documents?.[key]?.digest === expected.documents[key].digest));
}

export function documentPath(key, document) {
   if (!Object.hasOwn(paths, key)) return null;
   return document ? paths[key] + "?" + new URLSearchParams({ version: document.version, digest: document.digest }).toString() : paths[key];
}

export function matchesDocumentQuery(document, search) {
   const query = new URLSearchParams(search);
   if (!query.has("version") && !query.has("digest")) return true;
   return query.get("version") === document?.version && query.get("digest") === document?.digest;
}
