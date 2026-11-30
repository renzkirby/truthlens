import { Link } from "react-router-dom";
import { MessageCircle, ArrowUpRight, Share2 } from "lucide-react";
import { useNotification } from "../../hooks/useNotification";
import PartnerLogo from "./PartnerLogo";
import PublicationOptions from "./PublicationOptions";
import { buildApiUrl } from "../../utils/api";
import timeAgo from "../../utils/timeAgo";
import { categoryLabel, publicationLabel } from "../../utils/partnerPublishing";
import "./PartnerPublishing.css";

export default function PartnerPostCard({ post, isCommunity = false, onDeleted }) {
   const { addToast } = useNotification();
   const path = `${isCommunity ? "/community" : ""}/partner-posts/${post.id}`;
   async function share() {
      try {
         await navigator.clipboard.writeText(new URL(`/partner-posts/${post.id}`, window.location.origin).href);
         addToast({ type: "success", message: "Link copied." });
      } catch { addToast({ type: "error", message: "Open the publication to copy its link." }); }
   }
   const organization = post.organization;
   const category = categoryLabel(post.category);
   return (
      <article className="feed-card partner-post-card" aria-label={`${publicationLabel(post)} by ${organization.name}`}>
         <header className="partner-post-identity">
            <PartnerLogo logoUrl={organization.logo_url} organizationName={organization.name} size="compact" />
            <div className="partner-post-publisher">
               <Link to={`${isCommunity ? "/community" : ""}/partners/${organization.slug}`} className="partner-post-name">{organization.name}</Link>
               <div className="partner-post-meta">{publicationLabel(post)} · <time dateTime={post.published_at}>{timeAgo(post.published_at)}</time>{post.edited_at ? " · Edited" : ""}</div>
            </div>
            <PublicationOptions post={post} onCopyLink={share} onDeleted={onDeleted}/>
         </header>
         <div className="partner-post-card-body">
         {category && <p className="partner-post-category">{category}</p>}
         {post.title && <h2 className="partner-post-title"><Link to={path}>{post.title}</Link></h2>}
         {post.preview && <p className="partner-post-preview">{post.preview}{post.preview.length === 600 ? "…" : ""}</p>}
         {post.article_origin === "REPUBLISHED" && <p className="partner-post-meta partner-card-attribution">{post.republication_mode === "EXCERPT" ? "Excerpt or summary" : "Republished article"}</p>}
         {post.has_image && <Link to={path} className="partner-post-image-link" aria-label={`View ${publicationLabel(post).toLowerCase()} by ${organization.name}`}><img className="partner-post-image" src={buildApiUrl(`partner-posts/${post.id}/image/`)} alt={post.image_alt || "Publication image"} loading="lazy" /></Link>}
         </div>
         <footer className="partner-card-actions">
            <Link to={path}><MessageCircle size={16} aria-hidden="true" /> {post.comment_count || 0} comments</Link>
            <button type="button" onClick={share}><Share2 size={14} aria-hidden="true" /> Share</button>
            <Link to={path}>{post.content_type === "ARTICLE" ? "Read article" : "View post"} <ArrowUpRight size={16} aria-hidden="true" /></Link>
         </footer>
      </article>
   );
}
