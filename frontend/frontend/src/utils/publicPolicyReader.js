import { agreementFor } from "./legalPolicyPreview.js";

// Public documents only; never share or cache account acceptance status.
export function createPublicPolicyReader({ fetcher = (...args) => fetch(...args), now = Date.now, ttlMs = 30000 } = {}) {
   let cached = null;
   let pending = null;
   return function read(url, { allowCached = false } = {}) {
      if (pending?.url === url) return pending.promise;
      if (allowCached && cached?.url === url && now() - cached.at < ttlMs) {
         return Promise.resolve(cached.documents);
      }
      cached = null;
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 12000);
      const request = Promise.resolve()
         .then(() => fetcher(url, { signal: controller.signal, cache: "no-store" }))
         .then(async (response) => {
            if (!response.ok) {
               const error = new Error("Policy unavailable");
               error.status = response.status;
               throw error;
            }
            const data = await response.json();
            if (data?.preview !== true || !agreementFor(data.documents)) throw new Error("Invalid policy preview");
            if (pending?.promise === request) cached = { url, documents: data.documents, at: now() };
            return data.documents;
         }).finally(() => {
            clearTimeout(timer);
            if (pending?.promise === request) pending = null;
         });
      pending = { url, promise: request };
      return request;
   };
}
