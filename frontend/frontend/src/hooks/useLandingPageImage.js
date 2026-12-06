import { useCallback, useEffect, useState } from "react";
import { useAuth } from "./useAuth";

export function useLandingPageImage(endpoint, file = null) {
   const { authFetch } = useAuth();
   const [result, setResult] = useState(null);
   const [attempt, setAttempt] = useState(0);
   const retry = useCallback(() => setAttempt((current) => current + 1), []);
   useEffect(() => {
      let active = true;
      let objectUrl;
      const load = async () => {
         if (!endpoint && !file) return;
         try {
            const blob = file ? await Promise.resolve(file) : await authFetch(endpoint, { responseType: "blob" });
            if (!active) return;
            if (!(blob instanceof Blob) || !blob.size) throw new Error("Empty image response");
            objectUrl = URL.createObjectURL(blob);
            setResult({ endpoint, file, attempt, url: objectUrl, error: "" });
         } catch {
            if (active) setResult({ endpoint, file, attempt, url: "", error: "The image could not be loaded." });
         }
      };
      load();
      return () => {
         active = false;
         if (objectUrl) URL.revokeObjectURL(objectUrl);
      };
   }, [authFetch, endpoint, file, attempt]);

   if (!endpoint && !file) return { url: "", error: "", loading: false, retry };
   if (result?.endpoint !== endpoint || result?.file !== file || result?.attempt !== attempt) {
      return { url: "", error: "", loading: true, retry };
   }
   return { ...result, loading: false, retry };
}
