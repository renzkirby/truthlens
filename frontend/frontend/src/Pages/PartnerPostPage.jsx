import { useEffect, useState } from "react";
import { Link, useParams, useLocation, useNavigate } from "react-router-dom";
import { MessageCircle, Share2, ArrowUpRight } from "lucide-react";
import PublicationOptions from "../components/partners/PublicationOptions";
import { useAuth } from "../hooks/useAuth";
import { useCommunityAccess } from "../hooks/useCommunityAccess";
import { useNotification } from "../hooks/useNotification";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { buildApiUrl } from "../utils/api";
import { userFacingErrorMessage } from "../utils/userFacingError";
import { categoryLabel, publicationLabel } from "../utils/partnerPublishing";
import { richTextToPlain, safeRichTextHref } from "../components/richtext/documentUtils";
import RichTextRenderer from "../components/richtext/RichTextRenderer";
import RichTextEditor from "../components/richtext/RichTextEditor";
import PublicationConfirmDialog from "../components/partners/PublicationConfirmDialog";
import PartnerLogo from "../components/partners/PartnerLogo";
import CommunityReportDialog from "../components/community/CommunityReportDialog";
import timeAgo from "../utils/timeAgo";
import "../components/partners/PartnerPublishing.css";

export default function PartnerPostPage() {
   const { postId } = useParams();
   const { user } = useAuth();
   const { pathname } = useLocation();
   const isCommunity = pathname.startsWith("/community/");
   return <PartnerPostContent key={`${postId}:${user?.id || "guest"}`} postId={postId} isCommunity={isCommunity} />;
}

function PartnerPostContent({ postId, isCommunity }) {
   const navigate = useNavigate();
   const { user, authFetch } = useAuth();
   const { canContribute, canReport } = useCommunityAccess();
   const { addToast } = useNotification();
   const endpoint = buildApiUrl(`partner-posts/${postId}/`);
   const [post, setPost] = useState(null);
   const [error, setError] = useState("");
   const [version, setVersion] = useState(0);
   const [comments, setComments] = useState([]);
   const [commentsError, setCommentsError] = useState("");
   const [commentsReady, setCommentsReady] = useState(false);
   const [nextOffset, setNextOffset] = useState(null);
   const [loadingMore, setLoadingMore] = useState(false);
   const [body, setBody] = useState(null);
   const [reply, setReply] = useState(null);
   const [editing, setEditing] = useState(null);
   const [busy, setBusy] = useState(false);
   const [confirmation, setConfirmation] = useState(null);
   const [report, setReport] = useState(null);
   const [actionError, setActionError] = useState("");
   useDocumentTitle(post?.title || "Partner publication | TruthLens");

   useEffect(() => {
      let live = true;
      authFetch(endpoint).then(data => { if (live) { setPost(data); setError(""); } }).catch(err => {
         if (live) { setPost(null); setError(userFacingErrorMessage(err, { notFoundMessage: "This publication is no longer available.", fallback: "We couldn't load this publication." })); }
      });
      return () => { live = false; };
   }, [authFetch, endpoint, version, user?.id]);

   const visiblePostId = post?.id;
   useEffect(() => {
      if (!visiblePostId) return undefined;
      let live = true;
      authFetch(endpoint + "comments/").then(data => {
         if (live) { setComments(data.results || []); setNextOffset(data.next_offset); setCommentsError(""); setCommentsReady(true); }
      }).catch(err => {
         if (live) { setComments([]); setNextOffset(null); setCommentsError(userFacingErrorMessage(err, { fallback: "We couldn't load comments." })); setCommentsReady(true); }
      });
      return () => { live = false; };
   }, [authFetch, endpoint, version, visiblePostId, user?.id]);

   async function loadMore() {
      if (loadingMore || nextOffset == null) return;
      setLoadingMore(true);
      try {
         const data = await authFetch(endpoint + `comments/?offset=${nextOffset}`);
         setComments(previous => [...previous, ...(data.results || []).filter(row => !previous.some(old => old.id === row.id))]);
         setNextOffset(data.next_offset);
         setCommentsError("");
      } catch (err) { setCommentsError(userFacingErrorMessage(err)); }
      finally { setLoadingMore(false); }
   }

   async function submitComment(event) {
      event.preventDefault();
      if (busy || !richTextToPlain(body).trim() || !canContribute) return;
      setBusy(true); setActionError("");
      try {
         if (editing) await authFetch(endpoint + `comments/${editing.id}/`, { method: "PATCH", body: { expected_revision: editing.revision, comment_rich: body } });
         else await authFetch(endpoint + "comments/", { method: "POST", body: { comment_rich: body, parent_id: reply?.id || null } });
         setBody(null); setReply(null); setEditing(null); setVersion(v => v + 1);
         addToast({ type: "success", message: editing ? "Comment updated." : "Comment posted." });
      } catch (err) { setActionError(userFacingErrorMessage(err, { fallback: "We couldn't save your comment." })); }
      finally { setBusy(false); }
   }

   async function withdraw(comment, confirmed = false) {
      if (busy) return;
      if (!confirmed) {setConfirmation({title:"Remove comment?",message:"Existing replies will remain.",label:"Remove comment",destructive:true,action:()=>{setConfirmation(null);withdraw(comment,true);}});return;}
      setBusy(true); setActionError("");
      try {
         await authFetch(endpoint + `comments/${comment.id}/`, { method: "DELETE", body: { expected_revision: comment.revision } });
         setVersion(v => v + 1);
      } catch (err) { setActionError(userFacingErrorMessage(err)); }
      finally { setBusy(false); }
   }

   async function submitReport(values) {
      if (!report || busy) return;
      setBusy(true);
      try {
         await authFetch(endpoint + "report/", { method: "POST", body: { ...values, ...(report.commentId ? { comment_id: report.commentId } : {}) } });
         setReport(null);
         addToast({ type: "success", message: "Your report has been submitted to Platform Safety." });
      } catch (err) { addToast({ type: "error", message: userFacingErrorMessage(err, { fallback: "We couldn't submit your report." }) }); }
      finally { setBusy(false); }
   }

   async function share() {
      try { await navigator.clipboard.writeText(new URL(`/partner-posts/${postId}`, window.location.origin).href); addToast({ type: "success", message: "Link copied." }); }
      catch { addToast({ type: "error", message: "Copy the link from your browser address bar." }); }
   }

   if (!post) return <section className="partner-publication-page" aria-label="Partner publication"><Link to={isCommunity ? "/community" : "/partners"}>← {isCommunity ? "Community" : "Partners"}</Link>{error ? <div role="alert"><p>{error}</p><button type="button" onClick={() => setVersion(v => v+1)}>Try again</button></div> : <p role="status">Loading publication…</p>}</section>;
   const source = safeRichTextHref(post.original_source_url);
   const kind = publicationLabel(post);
   const isArticle = post.content_type === "ARTICLE";
   const publisherPath = `${isCommunity ? "/community" : ""}/partners/${post.organization.slug}`;
   const roots = comments.filter(row => !row.parent_id);
   const parentIds = new Set(roots.map(row => row.id));
   const ordered = roots.flatMap(root => [root, ...comments.filter(row => row.parent_id === root.id)]);
   ordered.push(...comments.filter(row => row.parent_id && !parentIds.has(row.parent_id)));
   return <section className="partner-publication-page partner-publication-detail" aria-label="Partner publication">
      <nav className="partner-publication-breadcrumb" aria-label="Breadcrumb">
         <Link to={isCommunity ? "/community" : "/partners"}>{isCommunity ? "Community" : "Partners"}</Link>
         <span aria-hidden="true">/</span>
         <Link to={publisherPath}>{post.organization.name}</Link>
      </nav>
      <article className={`partner-publication-body ${isArticle ? "partner-publication-body--article" : "partner-publication-body--post"}`} aria-label={`${kind} by ${post.organization.name}`}>
         <header className="partner-post-identity">
            <PartnerLogo logoUrl={post.organization.logo_url} organizationName={post.organization.name} size="compact"/>
            <div className="partner-post-publisher">
               <Link className="partner-post-name" to={publisherPath}>{post.organization.name}</Link>
               <div className="partner-post-meta"><time dateTime={post.published_at}>{new Date(post.published_at).toLocaleString(undefined,{dateStyle:"medium",timeStyle:"short"})}</time>{post.edited_at ? " · Edited" : ""}</div>
            </div>
            <PublicationOptions post={post} onCopyLink={share} onDeleted={()=>navigate(publisherPath,{replace:true})} disabled={busy || Boolean(report) || Boolean(confirmation)}/>
         </header>
         <p className="partner-post-category partner-detail-category">{[kind, categoryLabel(post.category)].filter(Boolean).join(" · ")}</p>
         {isArticle && <h1 className="partner-article-headline">{post.title}</h1>}
         <RichTextRenderer className="partner-detail-text" value={post.body_rich} fallbackText={post.body} profile={isArticle ? "publication" : "discussion"}/>
         {isArticle && post.byline && <p className="partner-detail-byline">By {post.byline}</p>}
         {isArticle && post.article_origin === "REPUBLISHED" && <aside className="partner-republication-attribution" aria-label="Original publication">
            <span>{post.republication_mode === "EXCERPT" ? "Excerpt or summary" : "Republished article"}</span>
            {post.original_published_at && <span>Originally published on <time dateTime={post.original_published_at}>{post.original_published_at}</time></span>}
            {source && <a href={source} target="_blank" rel="noopener noreferrer">View original publication <ArrowUpRight size={14} aria-hidden="true"/></a>}
         </aside>}
         {post.has_image && <figure className="partner-detail-figure"><img className="partner-post-image" src={endpoint + "image/"} alt={post.image_alt || "Publication image"}/>{post.image_credit && <figcaption>{post.image_credit}</figcaption>}</figure>}
         <footer className="partner-detail-actions">
            <a href="#partner-comments-heading"><MessageCircle size={17} aria-hidden="true"/> {post.comment_count || 0} comments</a>
            <button type="button" onClick={share}><Share2 size={16} aria-hidden="true"/> Share</button>
         </footer>
      </article>
      <section className="partner-publication-comments" aria-labelledby="partner-comments-heading">
         <h2 id="partner-comments-heading">Comments</h2>
         {!commentsReady && <p role="status">Loading comments…</p>}
         {commentsError && <div role="alert">{commentsError} <button type="button" onClick={() => setVersion(v => v + 1)}>Try again</button></div>}
         {commentsReady && !commentsError && !comments.length && <p>No comments yet.</p>}
         {ordered.map(row => <div className={`partner-comment ${row.parent_id ? "partner-comment--reply" : ""}`} key={row.id}>
            {row.unavailable ? <p className="partner-post-meta">This comment is no longer available.</p> : <>
               <Link to={`/user/${encodeURIComponent(row.commenter.username)}`} className="partner-post-name">@{row.commenter.username}</Link>
               <span className="partner-post-meta"> · {timeAgo(row.commented_at)}{row.edited_at ? " · Edited" : ""}</span>
               <RichTextRenderer value={row.comment_rich} fallbackText={row.comment_text} profile="comment" />
               <div className="partner-post-actions">
                  {user && canContribute && !row.parent_id && <button type="button" disabled={busy} onClick={() => {setReply(row); setEditing(null); setBody(null); document.getElementById("partner-comment-composer")?.scrollIntoView({block:"nearest"});}}>Reply</button>}
                  {user && row.can_edit && canContribute && <button type="button" disabled={busy} onClick={() => {setEditing(row);setReply(null);setBody(row.comment_rich);document.getElementById("partner-comment-composer")?.scrollIntoView({block:"nearest"});}}>Edit</button>}
                  {user && row.can_withdraw && <button type="button" disabled={busy} onClick={() => withdraw(row)}>Remove</button>}
                  {user && canReport && user.username !== row.commenter.username && <button type="button" onClick={() => setReport({label:"comment",commentId:row.id})}>Report</button>}
               </div>
            </>}
         </div>)}
         {nextOffset != null && <button type="button" disabled={loadingMore} onClick={loadMore}>{loadingMore ? "Loading…" : "Load more comments"}</button>}
         {actionError && <p role="alert">{actionError}</p>}
         {user && canContribute ? <form id="partner-comment-composer" onSubmit={submitComment}>
            {(reply || editing) && <div className="partner-post-actions"><span>{editing ? "Editing your comment" : `Replying to @${reply.commenter.username}`}</span><button type="button" disabled={busy} onClick={() => {setReply(null);setEditing(null);setBody(null);}}>Cancel</button></div>}
            <RichTextEditor value={body} onChange={setBody} profile="comment" ariaLabel={editing ? "Edit comment" : "Write a comment"} placeholder="Write a comment…" disabled={busy} />
            <button className="partner-primary-button" disabled={busy || !richTextToPlain(body).trim()} type="submit">{busy ? "Saving…" : editing ? "Save changes" : reply ? "Reply" : "Comment"}</button>
         </form> : <p className="partner-post-meta">{user ? "Your account cannot currently contribute to Community." : <Link to="/login">Sign in to comment or report.</Link>}</p>}
      </section>
      {confirmation && <PublicationConfirmDialog confirmation={confirmation} onClose={()=>setConfirmation(null)} busy={busy}/>}
      {report && <CommunityReportDialog key={report.commentId || post.id} open busy={busy} partnerPublication targetLabel={report.label} onClose={() => setReport(null)} onSubmit={submitReport} />}
   </section>;
}
