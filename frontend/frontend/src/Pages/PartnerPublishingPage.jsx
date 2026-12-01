import { useCallback, useEffect, useRef, useState } from "react";
import { FileText, Plus } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "../hooks/useAuth";
import { useCommunityAccess } from "../hooks/useCommunityAccess";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { useNotification } from "../hooks/useNotification";
import { buildApiUrl } from "../utils/api";
import { userFacingErrorMessage } from "../utils/userFacingError";
import { publicationLabel } from "../utils/partnerPublishing";
import { getWorkspaceMembership } from "../utils/workspace";
import Button from "../components/ui/Button";
import PublicationConfirmDialog from "../components/partners/PublicationConfirmDialog";
import PartnerPublicationComposer from "../components/partners/PartnerPublicationComposer";
import "../components/partners/PartnerPublishing.css";

const PAGE_SIZE = 10;
const STATES = [["published","Published"],["drafts","Drafts"],["removed","Removed"],["withdrawn","Withdrawn"]];

function publicationStateLabel(row) {
   if (row.state === "DRAFT") return "Draft";
   if (row.state === "REMOVED") return "Removed by Platform Safety";
   if (row.state === "WITHDRAWN") return "Withdrawn";
   return "Published";
}

function emptyStateCopy(state) {
   if (state === "drafts") return {
      title: "No drafts yet",
      description: "Start a private draft for your organization. You can publish it when the content is ready.",
   };
   if (state === "removed") return {
      title: "No removed publications",
      description: "Publications removed by Platform Safety will appear here for your organization to review.",
   };
   if (state === "withdrawn") return {
      title: "No withdrawn publications",
      description: "Publications your organization withdraws from public view will appear here.",
   };
   return {
      title: "No published publications yet",
      description: "Share an organization post or article with the TruthLens Community.",
   };
}

export default function PartnerPublishingPage() {
   const { organizationId } = useParams();
   const { user } = useAuth();
   return <PublishingContent key={`${organizationId}:${user?.id || "guest"}`} organizationId={organizationId} />;
}

function PublishingContent({ organizationId }) {
   const { user, authFetch } = useAuth();
   const { canContribute } = useCommunityAccess();
   const { addToast } = useNotification();
   const [query, setQuery] = useSearchParams();
   const endpoint = buildApiUrl(`organizations/${organizationId}/posts/`);
   const [state,setState] = useState("published");
   const [offset,setOffset] = useState(0);
   const [version,setVersion] = useState(0);
   const [result,setResult] = useState(null);
   const [error,setError] = useState("");
   const [loading,setLoading] = useState(true);
   const [editor,setEditor] = useState(null);
   const [opening,setOpening] = useState(null);
   const [busy,setBusy] = useState(false);
   const [confirmation,setConfirmation] = useState(null);
   const openingRef = useRef(false);
   const actionRef = useRef(false);
   const mounted = useRef(false);
   const createRequested = query.get("create") === "1";
   const editRequested = query.get("edit");
   useDocumentTitle("Organization publications | TruthLens");

   useEffect(() => {
      mounted.current = true;
      return () => { mounted.current = false; };
   }, []);

   useEffect(() => {
      let live = true;
      setLoading(true);
      setError("");
      authFetch(endpoint + `?state=${state}&limit=${PAGE_SIZE}&offset=${offset}`)
         .then(data => { if (live) setResult(data); })
         .catch(err => {
            if (live) {
               setResult(null);
               setError(userFacingErrorMessage(err,{fallback:"We couldn't load your organization's publications."}));
            }
         })
         .finally(() => { if (live) setLoading(false); });
      return () => { live = false; };
   },[authFetch,endpoint,state,offset,version]);

   const openPost = useCallback(async (row, requirePublishedEdit = false) => {
      if (openingRef.current || actionRef.current) return;
      openingRef.current = true;
      setOpening(row.id);
      try {
         const post = await authFetch(endpoint + `${encodeURIComponent(row.id)}/`);
         if (requirePublishedEdit && (post.state !== "PUBLISHED" || post.can_edit !== true)) {
            if (mounted.current) addToast({type:"error",message:"This publication is no longer available for editing."});
            return;
         }
         if (mounted.current) setEditor({post,generation:0});
      } catch (err) {
         if (mounted.current) addToast({type:"error",message:userFacingErrorMessage(err)});
      } finally {
         openingRef.current = false;
         if (mounted.current) setOpening(null);
      }
   }, [addToast, authFetch, endpoint]);

   useEffect(() => {
      if (!createRequested || loading || !result) return;
      if (result.can_create && canContribute) {
         setEditor({post:null,generation:0});
      } else {
         addToast({type:"error",message:"You cannot create a publication for this organization."});
      }
      const next = new URLSearchParams(query);
      next.delete("create");
      setQuery(next,{replace:true});
   },[createRequested,loading,result,canContribute,query,setQuery,addToast]);

   useEffect(() => {
      if (!editRequested || createRequested || loading || !result || openingRef.current || actionRef.current) return;
      const next = new URLSearchParams(query);
      next.delete("edit");
      setQuery(next,{replace:true});
      if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(editRequested)) {
         addToast({type:"error",message:"Invalid publication link."});
         return;
      }
      if (!result.can_create || !canContribute) {
         addToast({type:"error",message:"You cannot edit this publication."});
         return;
      }
      openPost({id:editRequested},true);
   },[editRequested,createRequested,loading,result,canContribute,query,setQuery,addToast,openPost]);

   const organization = result?.organization || getWorkspaceMembership(user,organizationId)?.organization;
   const canCreate = Boolean(result?.can_create && canContribute);
   const refresh = (nextState = state) => {
      setState(nextState);
      setOffset(0);
      setVersion(v=>v+1);
   };

   async function remove(row, confirmed = false) {
      if (actionRef.current || openingRef.current) return;
      const draft = row.state === "DRAFT";
      if (!confirmed) {
         setConfirmation({
            title:draft?"Discard draft?":"Withdraw publication?",
            message:draft
               ? "This draft will be permanently discarded."
               : "It will no longer be visible to Community readers.",
            label:draft?"Discard draft":"Withdraw publication",
            destructive:true,
            action:()=>{setConfirmation(null);remove(row,true);},
         });
         return;
      }
      actionRef.current = true;
      setBusy(true);
      try {
         await authFetch(endpoint + `${row.id}/`,{method:"DELETE",body:{expected_revision:row.revision}});
         addToast({type:"success",message:draft?"Draft discarded.":"Publication withdrawn."});
         refresh();
      } catch (err) {
         addToast({type:"error",message:userFacingErrorMessage(err)});
         if(err?.status===409 && mounted.current) refresh();
      } finally {
         actionRef.current = false;
         if (mounted.current) setBusy(false);
      }
   }

   if (editor) {
      return (
         <PartnerPublicationComposer
            key={`${editor.post?.id || "new"}:${editor.generation}`}
            organization={organization}
            initialPost={editor.post}
            endpoint={endpoint}
            canCreate={canCreate}
            publicAvailable={!!result?.public_profile_available}
            onClose={() => {setEditor(null);refresh();}}
            onSaved={nextState => {setEditor(null);refresh(nextState);}}
            onPersisted={nextState => {setState(nextState);setOffset(0);}}
            onReload={post => setEditor(previous=>({post,generation:(previous?.generation || 0)+1}))}
         />
      );
   }

   const empty = emptyStateCopy(state);
   return (
      <section className="partner-publication-page partner-management-page" aria-labelledby="partner-management-heading">
         <Link
            className="partner-page-back-link"
            to={organization?.slug && result?.public_profile_available ? `/community/partners/${organization.slug}` : "/workspace"}
         >
            ← {result?.public_profile_available ? "Organization profile" : "Verification Workspace"}
         </Link>

         <header className="partner-management-heading">
            <div className="partner-management-heading-copy">
               <span className="partner-management-eyebrow">Partner organization</span>
               <h1 id="partner-management-heading">Organization publications</h1>
               <p>
                  Manage posts and articles published as <strong>{organization?.name || "your organization"}</strong>.
               </p>
            </div>
            {canCreate && (
               <Button
                  leadingIcon={<Plus size={16}/>}
                  onClick={()=>setEditor({post:null,generation:0})}
                  disabled={loading || busy || !!opening}
               >
                  Create publication
               </Button>
            )}
         </header>

         {result && !result.public_profile_available && (
            <p role="note" className="partner-source-note">
               Your public profile is unavailable. You can prepare private drafts, but publishing requires an eligible public profile.
            </p>
         )}
         {result && !canContribute && (
            <p role="note" className="partner-source-note">
               Your Community contribution access is restricted. You can still view and remove eligible content.
            </p>
         )}

         <div className="partner-management-surface">
            <div className="partner-status-tabs" aria-label="Publication status">
               {STATES.map(([value,label])=>(
                  <button
                     key={value}
                     type="button"
                     aria-pressed={state===value}
                     disabled={busy || !!opening}
                     onClick={()=>{setState(value);setOffset(0);}}
                  >
                     {label}
                  </button>
               ))}
            </div>

            {loading && <p className="partner-management-loading" role="status">Loading {state}…</p>}
            {error && (
               <div className="partner-management-message" role="alert">
                  <p>{error}</p>
                  <Button variant="secondary" onClick={()=>setVersion(v=>v+1)}>Try again</Button>
               </div>
            )}

            {!loading && !error && result && (
               <>
                  {state === "drafts" && (
                     <p className="partner-management-context">
                        Drafts are private to eligible members of your organization. Members can continue each other's drafts.
                     </p>
                  )}

                  {result.results.length === 0 ? (
                     <section className="partner-management-empty" aria-labelledby="partner-management-empty-title">
                        <span className="partner-management-empty-icon" aria-hidden="true"><FileText size={24}/></span>
                        <h2 id="partner-management-empty-title">{empty.title}</h2>
                        <p>{empty.description}</p>
                        {state === "published" && canCreate && (
                           <Button
                              leadingIcon={<Plus size={16}/>}
                              onClick={()=>setEditor({post:null,generation:0})}
                           >
                              Create publication
                           </Button>
                        )}
                     </section>
                  ) : (
                     <div className="partner-post-list">
                        {result.results.map(row=>(
                           <article key={row.id} className="partner-management-row">
                              <div className="partner-management-row-heading">
                                 <span className="partner-management-type">{publicationLabel(row)}</span>
                                 <span className={`partner-management-state partner-management-state--${row.state.toLowerCase()}`}>
                                    {publicationStateLabel(row)}
                                 </span>
                              </div>
                              <h2>{row.title || row.preview?.trim().slice(0,80) || (row.content_type==="ARTICLE"?"Untitled article":"Untitled post")}</h2>
                              {row.preview && row.title && <p className="partner-management-preview">{row.preview.trim().slice(0,180)}{row.preview.trim().length > 180 ? "…" : ""}</p>}
                              <p className="partner-post-meta">
                                 {row.state === "DRAFT"
                                    ? `Last saved by @${row.updated_by || "unavailable"}`
                                    : `Published by @${row.published_by || "unavailable"}`}
                                 {" · "}
                                 {new Date(row.updated_at).toLocaleString()}
                              </p>
                              <div className="partner-post-actions">
                                 <Button
                                    variant="secondary"
                                    loading={opening===row.id}
                                    disabled={busy || !!opening}
                                    onClick={()=>openPost(row)}
                                 >
                                    {row.can_edit && canContribute ? row.state==="DRAFT"?"Continue editing":"Edit" : "View details"}
                                 </Button>
                                 {row.state==="PUBLISHED" && result.public_profile_available && (
                                    <Link className="partner-inline-action" to={`/community/partner-posts/${row.id}`}>View publication</Link>
                                 )}
                                 {row.can_remove && (
                                    <Button variant="ghost" disabled={busy || !!opening} onClick={()=>remove(row)}>
                                       {row.state==="DRAFT"?"Discard":"Withdraw"}
                                    </Button>
                                 )}
                              </div>
                           </article>
                        ))}
                     </div>
                  )}

                  <nav className="partner-post-actions partner-management-pagination" aria-label="Publication pages">
                     {offset>0 && <Button variant="secondary" onClick={()=>setOffset(Math.max(0,offset-PAGE_SIZE))}>Previous</Button>}
                     {result.next_offset!=null && <Button variant="secondary" onClick={()=>setOffset(result.next_offset)}>Next</Button>}
                  </nav>
               </>
            )}
         </div>

         {confirmation && (
            <PublicationConfirmDialog confirmation={confirmation} onClose={()=>setConfirmation(null)} busy={busy}/>
         )}
      </section>
   );
}
