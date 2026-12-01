import { useEffect, useState } from "react";
import { useAuth } from "../../hooks/useAuth";
import { buildApiUrl } from "../../utils/api";
import { userFacingErrorMessage } from "../../utils/userFacingError";
import PartnerPostCard from "./PartnerPostCard";

export default function PartnerPostsPanel({ slug, isCommunity, createAction, manageAction }) {
   const { authFetch } = useAuth();
   const [kind, setKind] = useState("");
   const [offset, setOffset] = useState(0);
   const [version, setVersion] = useState(0);
   const [result, setResult] = useState({ key: "", rows: [], next: null, error: "", loading: true });
   const key = `${slug}:${kind}:${offset}:${version}`;
   useEffect(() => {
      let live = true;
      const query = new URLSearchParams({ limit: "6", offset: String(offset) });
      if (kind) query.set("content_type", kind);
      authFetch(buildApiUrl(`partners/${slug}/posts/?${query}`))
         .then(data => { if (live) setResult({ key, rows: data.results || [], next: data.next_offset, error: "", loading: false }); })
         .catch(error => { if (live) setResult({ key, rows: [], next: null, loading: false,
            error: userFacingErrorMessage(error, { fallback: "We couldn't load partner posts. Try again." }) }); });
      return () => { live = false; };
   }, [authFetch, slug, kind, offset, key]);
   const current = result.key === key ? result : { rows: [], next: null, loading: true, error: "" };
   return <section className="partner-posts-panel" aria-busy={current.loading}>
      <div className="partner-profile-posts-toolbar">
         <div className="partner-publishing-filters" aria-label="Publication format">
            {[["", "All"], ["POST", "Posts"], ["ARTICLE", "Articles"]].map(([value,label]) => <button type="button" key={label} aria-pressed={kind === value} onClick={() => { setKind(value); setOffset(0); }}>{label}</button>)}
         </div>
         {(manageAction || createAction) && <div className="partner-profile-posts-actions">{manageAction}{createAction}</div>}
      </div>
      {current.loading && <p role="status">Loading publications…</p>}
      {current.error && <div role="alert"><p>{current.error}</p><button type="button" onClick={() => setVersion(v => v + 1)}>Try again</button></div>}
      {!current.loading && !current.error && !current.rows.length && <div className="partner-profile-posts-empty"><strong>No publications yet</strong><span>This organization has not published any {kind === "POST" ? "posts" : kind === "ARTICLE" ? "articles" : "posts or articles"} in this view.</span></div>}
      <div className="partner-post-list">{current.rows.map(post => <PartnerPostCard key={post.id} post={post} isCommunity={isCommunity} onDeleted={()=>{setOffset(0);setVersion(v=>v+1);}} />)}</div>
      {!current.loading && !current.error && <nav className="partner-post-actions" aria-label="Publication pages">
         {offset > 0 && <button type="button" onClick={() => setOffset(Math.max(0, offset - 6))}>Previous</button>}
         {current.next != null && <button type="button" onClick={() => setOffset(current.next)}>Next</button>}
      </nav>}
   </section>;
}
