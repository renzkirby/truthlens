import { buildCommunityFeedQuery } from "../Pages/communityFeedFilters.js";

export function buildMixedFeedQuery(filters, kind = "all") {
   const query = new URLSearchParams(buildCommunityFeedQuery(kind === "partner_posts"
      ? { searchTerm: filters.searchTerm, sortOrder: filters.sortOrder }
      : filters));
   query.set("content_type", kind);
   return query.toString();
}

export function normalizeMixedFeed(payload) {
   return (payload?.results || []).flatMap((item) => {
      if (!item?.content || !item.id) return [];
      if (item.item_type === "THREAD") return [item.content];
      if (item.item_type === "ORGANIZATION_POST") return [{ ...item.content, item_type: item.item_type }];
      return [];
   });
}

export function feedItemKey(item) {
   return `${item.item_type || "THREAD"}:${item.id}`;
}

export function publicationLabel(post) {
   return post.content_type === "ARTICLE" ? "Article" : "Post";
}

export function categoryLabel(value) {
   return ({ GENERAL: "General", MEDIA_LITERACY: "Media literacy", ANNOUNCEMENT: "Announcement",
      ADVISORY: "Advisory", WARNING: "Warning", EVENT: "Event" })[value] || "";
}


const PUBLISHING_ROLES = new Set(["ADMIN", "LEAD_VERIFIER", "VERIFICATION_REVIEWER", "RESEARCHER"]);

export function canManagePartnerPublications(user, organizationId) {
   if (!organizationId || !user || user.community_identity?.can_participate === false) return false;
   return (user.workspace?.memberships || []).some(membership =>
      String(membership.organization?.id) === String(organizationId)
      && membership.organization?.verification_status === "VERIFIED"
      && membership.organization?.partner_status === "ACTIVE"
      && PUBLISHING_ROLES.has(membership.role));
}

export function partnerPublishingPath(organizationId) {
   return `/community/organizations/${encodeURIComponent(organizationId)}/posts`;
}

export function publicationEditorFields(post = {}) {
   const article = post.content_type === "ARTICLE";
   return {
      content_type: article ? "ARTICLE" : "POST",
      category: post.category || "",
      title: article ? post.title || "" : "",
      body_rich: post.body_rich || null,
      byline: article ? post.byline || "" : "",
      article_origin: article ? post.article_origin || "ORIGINAL" : "",
      republication_mode: article ? post.republication_mode || "" : "",
      original_source_url: article ? post.original_source_url || "" : "",
      original_published_at: article ? post.original_published_at || "" : "",
   };
}

export function publicationContentPayload(fields) {
   const article = fields.content_type === "ARTICLE";
   const republished = article && fields.article_origin === "REPUBLISHED";
   return {
      category: fields.category,
      body_rich: fields.body_rich,
      title: article ? fields.title.trim() : "",
      byline: article ? fields.byline.trim() : "",
      article_origin: article ? fields.article_origin : "",
      republication_mode: republished ? fields.republication_mode : "",
      original_source_url: republished ? fields.original_source_url.trim() : "",
      original_published_at: republished ? fields.original_published_at || null : null,
   };
}

export function publicationImageIssue(file, alt, credit, rights) {
   if (!file) return "";
   if (file.size > 5 * 1024 * 1024 || file.size <= 0) return "Choose an image no larger than 5 MiB.";
   if (file.type && !["image/jpeg", "image/png", "image/webp"].includes(file.type)) return "Choose a JPEG, PNG or WebP image.";
   if (alt.trim().length > 500) return "Image description must be 500 characters or fewer.";
   if (credit.trim().length > 255) return "Enter an image credit of up to 255 characters.";
   if (!rights) return "Confirm that you have permission to use the image.";
   return "";
}

export function republicationFieldErrors(payload) {
   const errors = {};
   if (!["FULL", "EXCERPT"].includes(payload.republication_mode)) errors.republication_mode = "Select a republication format.";
   try {
      const url = new URL(payload.original_source_url);
      if (!/^https?:\/\//i.test(payload.original_source_url) || !["http:", "https:"].includes(url.protocol) || !url.hostname) throw new Error("Invalid URL");
   } catch {
      errors.original_source_url = payload.original_source_url ? "Enter a valid HTTP or HTTPS article URL." : "Enter the original article URL.";
   }
   return errors;
}

// Public cards deliberately carry no private actor or revision fields. Only
// a current authorized management response may enable a mutation shortcut.
export function publicationManagementActions(post, managed) {
   if (!post?.id || !post.organization?.id || managed?.id !== post.id
      || managed.organization?.id !== post.organization.id || managed.state !== "PUBLISHED"
      || !Number.isSafeInteger(managed.revision) || managed.revision < 1) return null;
   return { revision: managed.revision, canEdit: managed.can_edit === true, canRemove: managed.can_remove === true };
}
