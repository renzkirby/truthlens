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
