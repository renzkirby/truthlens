import { useCallback, useEffect, useState } from "react";
import { buildApiUrl } from "../utils/api";
import { LEGAL_PREVIEW_ENABLED } from "../utils/legalPolicyPreview";
import { createPublicPolicyReader } from "../utils/publicPolicyReader";

const readDocuments = createPublicPolicyReader();

export default function useLegalPreviewDocuments({ allowCached = false } = {}) {
   const [state, setState] = useState({ documents: null, error: false, status: null });
   const [attempt, setAttempt] = useState(0);
   const retry = useCallback(() => {
      setState({ documents: null, error: false, status: null });
      setAttempt((value) => value + 1);
   }, []);
   useEffect(() => {
      if (!LEGAL_PREVIEW_ENABLED) return;
      let active = true;
      readDocuments(buildApiUrl("legal/policies/"), { allowCached: allowCached && attempt === 0 })
         .then((documents) => {
            if (active) setState({ documents, error: false, status: null });
         }).catch((error) => {
            if (active) setState({ documents: null, error: true, status: error?.status ?? null });
         });
      return () => { active = false; };
   }, [attempt, allowCached]);
   return { ...state, retry, loading: LEGAL_PREVIEW_ENABLED && !state.documents && !state.error };
}
