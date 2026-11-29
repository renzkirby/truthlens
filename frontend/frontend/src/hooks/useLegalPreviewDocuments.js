import { useCallback, useEffect, useState } from "react";
import { buildApiUrl } from "../utils/api";
import { LEGAL_PREVIEW_ENABLED, agreementFor } from "../utils/legalPolicyPreview";

export default function useLegalPreviewDocuments() {
   const [state, setState] = useState({ documents: null, error: false });
   const [attempt, setAttempt] = useState(0);
   const retry = useCallback(() => {
      setState({ documents: null, error: false });
      setAttempt((value) => value + 1);
   }, []);
   useEffect(() => {
      if (!LEGAL_PREVIEW_ENABLED) return;
      const controller = new AbortController();
      fetch(buildApiUrl("legal/policies/"), { signal: controller.signal, cache: "no-store" })
         .then(async (response) => {
            if (!response.ok) throw new Error("Policy unavailable");
            const data = await response.json();
            if (data.preview !== true || !agreementFor(data.documents)) throw new Error("Invalid policy preview");
            if (!controller.signal.aborted) setState({ documents: data.documents, error: false });
         }).catch(() => {
            if (!controller.signal.aborted) setState({ documents: null, error: true });
         });
      return () => controller.abort();
   }, [attempt]);
   return { ...state, retry, loading: LEGAL_PREVIEW_ENABLED && !state.documents && !state.error };
}
