import test from "node:test";
import assert from "node:assert/strict";
import { createPublicPolicyReader } from "./publicPolicyReader.js";

const documents = { terms: { version: "1.0", digest: "a".repeat(64) }, privacy: { version: "1.0", digest: "b".repeat(64) } };
const success = () => ({ ok: true, json: async () => ({ preview: true, documents }) });

test("concurrent requests share one fetch and reader navigation reuses a short-lived response", async () => {
   let calls = 0, time = 0;
   const read = createPublicPolicyReader({ fetcher: async () => { calls++; return success(); }, now: () => time });
   const first = read("/policies");
   assert.equal(first, read("/policies"));
   assert.deepEqual(await first, documents);
   assert.deepEqual(await read("/policies", { allowCached: true }), documents);
   assert.equal(calls, 1);
   time = 30000;
   await read("/policies", { allowCached: true });
   assert.equal(calls, 2);
   await read("/policies");
   assert.equal(calls, 3);
});

test("a failed read is not cached and preserves the HTTP status", async () => {
   let calls = 0;
   const read = createPublicPolicyReader({ fetcher: async () => ++calls === 1 ? { ok: false, status: 429 } : success() });
   await assert.rejects(read("/policies"), { status: 429 });
   assert.deepEqual(await read("/policies", { allowCached: true }), documents);
   assert.equal(calls, 2);
});

test("invalid document bundles cannot be cached", async () => {
   let calls = 0;
   const read = createPublicPolicyReader({ fetcher: async () => ++calls === 1 ? { ok: true, json: async () => ({ preview: true }) } : success() });
   await assert.rejects(read("/policies"), /Invalid policy preview/);
   await read("/policies", { allowCached: true });
   assert.equal(calls, 2);
});
