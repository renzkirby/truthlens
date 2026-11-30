import test from "node:test";
import assert from "node:assert/strict";
import { buildMixedFeedQuery, normalizeMixedFeed, feedItemKey, categoryLabel } from "./partnerPublishing.js";

test("mixed feed retains discussion filters", () => {
   const query = new URLSearchParams(buildMixedFeedQuery({ searchTerm: "news", topic: "EDUCATION", sortOrder: "oldest", claimType: "TEXT" }, "all"));
   assert.equal(query.get("content_type"), "all");
   assert.equal(query.get("topic"), "EDUCATION");
   assert.equal(query.get("claim_type"), "TEXT");
   assert.equal(query.get("search"), "news");
});
test("partner-only feed omits claim filters", () => {
   const query = new URLSearchParams(buildMixedFeedQuery({ searchTerm: "news", topic: "EDUCATION", claimType: "TEXT", assessmentSource: "human" }, "partner_posts"));
   assert.equal(query.get("content_type"), "partner_posts");
   assert.equal(query.get("search"), "news");
   for (const field of ["topic", "claim_type", "assessment_source"]) assert.equal(query.has(field), false);
});
test("mixed responses preserve order and typed identities", () => {
   const result = normalizeMixedFeed({ results: [{ id: "a", item_type: "THREAD", content: {id:"a"} }, { id:"a",item_type:"ORGANIZATION_POST", content:{id:"a",title:"Test"} }, {id:"b",item_type:"UNSUPPORTED",content:{id:"b"}}]});
   assert.equal(result.length,2);
   assert.notEqual(feedItemKey(result[0]),feedItemKey(result[1]));
   assert.equal(result[1].title,"Test");
   assert.equal(categoryLabel("MEDIA_LITERACY"),"Media literacy");
});


import { canManagePartnerPublications, publicationEditorFields, publicationContentPayload, publicationImageIssue, republicationFieldErrors } from "./partnerPublishing.js";

test("only eligible organization membership shows publishing entry", () => {
   const user = { workspace: { memberships: ["ADMIN", "LEAD_VERIFIER", "VERIFICATION_REVIEWER", "RESEARCHER"].map(role => ({
      role, organization: { id: role, verification_status: "VERIFIED", partner_status: "ACTIVE" },
   })) } };
   for (const membership of user.workspace.memberships) assert.equal(canManagePartnerPublications(user, membership.role), true);
   assert.equal(canManagePartnerPublications(user, "outsider"), false);
   assert.equal(canManagePartnerPublications({...user, community_identity:{can_participate:false}}, "ADMIN"), false);
   user.workspace.memberships[0].organization.partner_status = "SUSPENDED";
   assert.equal(canManagePartnerPublications(user, "ADMIN"), false);
});

test("article-only fields never leak into post or original article payloads", () => {
   const fields = publicationEditorFields({ content_type:"ARTICLE", article_origin:"REPUBLISHED", title:" Example ", original_source_url:"https://example.org", original_published_at:"2026-01-01", republication_mode:"FULL" });
   assert.equal(publicationContentPayload(fields).title,"Example");
   assert.equal(publicationContentPayload(fields).original_source_url,"https://example.org");
   const original = publicationContentPayload({...fields, article_origin:"ORIGINAL"});
   assert.equal(original.original_source_url,"");
   assert.equal(original.original_published_at,null);
   const post = publicationContentPayload({...fields, content_type:"POST"});
   assert.equal(post.title,"");
   assert.equal(post.article_origin,"");
});

test("image selection permits optional description but enforces size, format and rights", () => {
   const file = {size: 200, type:"image/png"};
   assert.equal(publicationImageIssue(file, "Poster", "", true),"");
   assert.equal(publicationImageIssue(file, "", "", true), "");
   assert.ok(publicationImageIssue(file, "x".repeat(501), "", true));
   assert.ok(publicationImageIssue(file, "Poster", "", false));
   assert.ok(publicationImageIssue({...file,size:6*1024*1024}, "Poster", "", true));
   assert.ok(publicationImageIssue({...file,type:"image/svg+xml"}, "Poster", "", true));
});

test("republication errors distinguish missing format from invalid URL", () => {
   assert.deepEqual(republicationFieldErrors({republication_mode:"", original_source_url:"https://example.org/article"}), {republication_mode:"Select a republication format."});
   assert.deepEqual(republicationFieldErrors({republication_mode:"EXCERPT", original_source_url:"javascript:alert(1)"}), {original_source_url:"Enter a valid HTTP or HTTPS article URL."});
   assert.deepEqual(republicationFieldErrors({republication_mode:"FULL", original_source_url:"https://example.org/article"}), {});
});

import { publicationManagementActions } from "./partnerPublishing.js";
test("publication shortcuts require matching authoritative published management response",()=>{
   const post={id:"post-a",organization:{id:"org-a"}};
   const managed={...post,state:"PUBLISHED",revision:3,can_edit:true,can_remove:true};
   assert.deepEqual(publicationManagementActions(post,managed),{revision:3,canEdit:true,canRemove:true});
   assert.deepEqual(publicationManagementActions(post,{...managed,can_edit:false,can_remove:false}),{revision:3,canEdit:false,canRemove:false});
   assert.deepEqual(publicationManagementActions(post,{...managed,can_edit:false}),{revision:3,canEdit:false,canRemove:true});
   for(const row of [null,{...managed,id:"post-b"},{...managed,organization:{id:"org-b"}},{...managed,state:"DRAFT"},{...managed,state:"WITHDRAWN"},{...managed,state:"REMOVED"},{...managed,revision:0},{...managed,revision:"3"}]) assert.equal(publicationManagementActions(post,row),null);
});
