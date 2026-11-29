import { buildCommunityFeedQuery } from "../Pages/communityFeedFilters.js";

export const PARTNER_PUBLISHING_ENABLED = import.meta.env?.VITE_PARTNER_COMMUNITY_PUBLISHING_ENABLED === "true";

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
