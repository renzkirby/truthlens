import { useEffect, useState } from "react";
import { useAuth } from "./useAuth";

export function useLandingPageImage(endpoint, file = null) {
   const { authFetch } = useAuth();
   const [result, setResult] = useState(null);
   useEffect(() => {
      let active = true;
      let objectUrl;
      const load = async () => {
         if (!endpoint && !file) return;
         try {
            const blob = file ? await Promise.resolve(file) : await authFetch(endpoint, { responseType: "blob" });
            if (!active) return;
            objectUrl = URL.createObjectURL(blob);
            setResult({ endpoint, file, url: objectUrl, error: "" });
         } catch {
            if (active) setResult({ endpoint, file, url: "", error: "The image could not be loaded." });
         }
      };
      load();
      return () => {
         active = false;
         if (objectUrl) URL.revokeObjectURL(objectUrl);
      };
   }, [authFetch, endpoint, file]);

   if (!endpoint && !file) return { url: "", error: "", loading: false };
   if (result?.endpoint !== endpoint || result?.file !== file) return { url: "", error: "", loading: true };
   return { ...result, loading: false };
}
